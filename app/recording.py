"""Doubao recording ASR 2.0 with one temporary TOS object per attempt."""

import asyncio
import json
import re
from functools import partial
from uuid import uuid4

import httpx
import tos

from . import config, doubao
from .doubao import DoubaoError
from .progress import TransferRate
from .subtitles import Cue, srt
from .translate import save

API = "https://openspeech.bytedance.com/api/v3/auc/bigmodel"
PENDING = "tos-pending.json"
PREFIX = "jimaku/tmp-audio/"
SUCCESS = "20000000"
WAITING = {"20000001", "20000002"}
# Standard jobs can queue for up to three hours. Delete the object as soon as we finish.
MAX_WAIT = 3 * 3600
LINK_TTL = MAX_WAIT + 600


def settings():
    cfg = config.tos_settings()
    missing = [k for k, v in cfg.items() if not v]
    if missing:
        raise DoubaoError("文件版需要在 .env 配置 " + "、".join(missing) + "。也可选择流式版。")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]", cfg["TOS_BUCKET"]) or not re.fullmatch(
        r"[a-z]{2}-[a-z0-9-]+", cfg["TOS_REGION"]
    ):
        raise DoubaoError("请核对 TOS 桶名和地域 ID（如 cn-beijing），无需填写网址。")
    return cfg


def storage(cfg):
    region = cfg["TOS_REGION"]
    return tos.TosClientV2(
        cfg["TOS_ACCESS_KEY_ID"],
        cfg["TOS_SECRET_ACCESS_KEY"],
        f"https://tos-{region}.volces.com",
        region,
        max_retry_count=0,
        dns_cache_time=0,
    )


def upload(cfg, item, audio, marker, listener):
    client = storage(cfg)
    try:
        uploaded = client.put_object_from_file(
            item["bucket"],
            item["key"],
            str(audio),
            content_type="audio/wav",
            data_transfer_listener=listener,
            storage_class=tos.StorageClassType.Storage_Class_Standard,
            forbid_overwrite=True,
        )
        if uploaded.version_id:
            item["version"] = uploaded.version_id
            save(marker, json.dumps(item))
        return client.pre_signed_url(
            tos.HttpMethodType.Http_Method_Get, item["bucket"], item["key"], expires=LINK_TTL
        ).signed_url
    finally:
        client.close()


def delete(cfg, item):
    client = storage(cfg)
    try:
        client.delete_object(item["bucket"], item["key"], version_id=item.get("version"))
    finally:
        client.close()


async def cleanup(folder, cfg=None):
    marker = folder / PENDING
    if not marker.exists():
        return
    cfg = cfg or settings()
    item = json.loads(marker.read_text())
    if (
        cfg["TOS_BUCKET"] != item["bucket"]
        or cfg["TOS_REGION"] != item["region"]
        or not re.fullmatch(re.escape(PREFIX) + r"[0-9a-f]{32}\.wav", item["key"])
    ):
        raise DoubaoError("待清理的 TOS 对象与当前配置不符，请检查任务目录中的 tos-pending.json。")
    for attempt in range(3):
        try:
            await asyncio.to_thread(delete, cfg, item)
            marker.unlink(missing_ok=True)
            return
        except (tos.exceptions.TosError, OSError):
            if attempt < 2:
                await asyncio.sleep(2**attempt)
    raise DoubaoError(
        f"TOS 临时音频删除未确认，请检查删除权限和 {item['key']}。重启或重试会再次清理。"
    )


async def request(client, method, headers, body):
    res = await client.post(f"{API}/{method}", headers=headers, json=body)
    status = res.headers.get("X-Api-Status-Code", "")
    code = status if re.fullmatch(r"\d{8}", status) else f"HTTP {res.status_code}"
    if res.status_code in (401, 403):
        reason = (res.headers.get("X-Api-Message", "") + res.text[:500]).lower()
        if "not granted" in reason:
            hint = "本项目尚未获得录音文件识别 2.0 权限，请核实开通状态。"
        elif "quota" in reason or "balance" in reason:
            hint = "请检查试用额度、账户余额或并发限制。"
        else:
            hint = "请核对 DOUBAO_API_KEY 和录音文件识别 2.0 权限。"
        raise DoubaoError(f"豆包文件版拒绝访问（{method} · {code}）。{hint}")
    if status == "20000003":
        raise DoubaoError("豆包没有检测到人声，请检查音轨。")
    if not res.is_success or status not in WAITING | {SUCCESS}:
        raise DoubaoError(f"豆包录音文件识别失败（{code}），请检查服务和 TOS 下载权限。")
    return status, res


async def recognize(link, progress):
    headers = {
        "X-Api-Key": doubao.require_key(),
        "X-Api-Resource-Id": "volc.seedasr.auc",
        "X-Api-Request-Id": str(uuid4()),
    }
    payload = {
        "audio": {"url": link, "format": "wav", "language": "ja-JP"},
        "request": {
            "model_name": "bigmodel",
            "enable_punc": True,
            "enable_itn": True,
            "show_utterances": True,
        },
    }
    async with httpx.AsyncClient(timeout=30) as client:
        _, res = await request(client, "submit", {**headers, "X-Api-Sequence": "-1"}, payload)
        headers["X-Api-Request-Id"] = res.headers.get(
            "X-Api-Request-Id", headers["X-Api-Request-Id"]
        )
        progress(0.3)
        # Only retry read-only queries. Re-submitting after a timeout may bill twice.
        failures = 0
        delay = 1
        async with asyncio.timeout(MAX_WAIT):
            while True:
                await asyncio.sleep(delay)
                delay = min(8, delay * 1.5)
                try:
                    status, res = await request(client, "query", headers, {})
                except httpx.TransportError:
                    failures += 1
                    if failures >= 4:
                        raise
                    continue
                failures = 0
                if status == SUCCESS:
                    return res.json()
                if status == "20000001":
                    progress(0.5)


async def transcribe(audio, seconds, progress):
    cfg = settings()
    doubao.require_key()
    if seconds > 5 * 3600 or audio.stat().st_size > 512_000_000:
        raise DoubaoError("文件版仅支持 512 MB、5 小时以内的音轨，请改用豆包流式版。")
    marker = audio.parent / PENDING
    await cleanup(audio.parent, cfg)
    item = {
        "bucket": cfg["TOS_BUCKET"],
        "region": cfg["TOS_REGION"],
        "key": f"{PREFIX}{uuid4().hex}.wav",
    }
    # Persist the random name before PUT so a crash doesn't orphan an untraceable object.
    save(marker, json.dumps(item))
    loop = asyncio.get_running_loop()
    rate = TransferRate()

    def transferred(sent, total, chunk, event):
        # The SDK invokes this on the PUT thread. Only the loop can mutate the job.
        if total > 0 and chunk > 0 and (sample := rate.sample(sent)):
            percent = min(99, sent * 100 // total)
            sample["percent"] = percent
            # Reserve the first 20% of the recognition stage for the upload.
            loop.call_soon_threadsafe(partial(progress, 0.2 * percent / 100, transfer=sample))

    try:
        put = asyncio.create_task(asyncio.to_thread(upload, cfg, item, audio, marker, transferred))
        try:
            link = await asyncio.shield(put)
        except asyncio.CancelledError:
            # A thread can't be cancelled. Never DELETE while PUT is still in flight.
            await asyncio.gather(put, return_exceptions=True)
            raise
        progress(0.2)
        data = await recognize(link, progress)
        rows = doubao.final_rows(data, round(seconds * 1000))
        if not rows:
            raise DoubaoError("豆包没有识别到有效日语语音。")
        cues = [Cue(*row) for row in rows]
        save(audio.parent / "recognition.srt", srt(cues, "ja"))
        progress(0.95)
        return cues
    except (tos.exceptions.TosError, OSError, httpx.HTTPError, TimeoutError) as exc:
        raise DoubaoError(
            f"豆包文件版请求失败（{type(exc).__name__}），请检查网络、桶配置和权限。"
        ) from None
    except (ValueError, TypeError, KeyError, AttributeError):
        raise DoubaoError("豆包录音文件识别返回的结果无效。") from None
    finally:
        await cleanup(audio.parent, cfg)
