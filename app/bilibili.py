"""Bilibili Open Platform, server-side video submission (ARC_BASE)."""

import asyncio
import hashlib
import hmac
import json
import logging
import os
import time
from dataclasses import dataclass
from fractions import Fraction
from uuid import uuid4

import httpx
from dotenv import dotenv_values
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .config import ROOT
from .covers import Cover, CoverKey
from .pipeline import CommandError, probe
from .progress import TransferRate

ARCHIVE = "https://member.bilibili.com/arcopen/fn/archive/"
UPLOAD = "https://openupos.bilivideo.com/video/v2/"
SMALL_LIMIT = 100 * 1024**2
PART_SIZE = 10 * 1024**2
MAX_SIZE = 4 * 1024**3
DESC_LIMIT = 249

# httpx logs the full URL at INFO, including the platform's query-string credentials.
logging.getLogger("httpx").addFilter(lambda record: "upload_token=" not in record.getMessage())


class BiliError(Exception):
    """A local, safe-to-display error. Never include request URLs, headers or raw responses."""


class Rejected(BiliError):
    """The platform returned an explicit non-zero business code."""


@dataclass(frozen=True, repr=False)
class Credentials:
    client_id: str
    secret: str
    token: str

    @classmethod
    def load(cls):
        env = dotenv_values(ROOT / ".env")
        values = [
            (os.environ.get(name, env.get(name)) or "").strip()
            for name in ("BILIBILI_CLIENT_ID", "BILIBILI_APP_SECRET", "BILIBILI_ACCESS_TOKEN")
        ]
        return cls(*values) if all(values) else None

    def headers(self, body: bytes):
        signed = {
            "x-bili-accesskeyid": self.client_id,
            "x-bili-content-md5": hashlib.md5(body, usedforsecurity=False).hexdigest(),
            "x-bili-signature-method": "HMAC-SHA256",
            "x-bili-signature-nonce": str(uuid4()),
            "x-bili-signature-version": "2.0",
            "x-bili-timestamp": str(int(time.time())),
        }
        canonical = "\n".join(f"{k}:{signed[k]}" for k in sorted(signed))
        return {
            **signed,
            "Authorization": hmac.digest(self.secret.encode(), canonical.encode(), "sha256").hex(),
            "Access-Token": self.token,
            "Accept": "application/json",
            "Content-Type": "application/json",
        }


class SeasonTarget(BaseModel):
    """Local intent only. This is not a field in the video or Open Platform payload."""

    model_config = ConfigDict(extra="forbid", strict=True)
    uid: int = Field(gt=0)
    season_id: int = Field(gt=0)
    section_id: int = Field(gt=0)
    title: str = Field(min_length=1, max_length=500)
    section_title: str = Field(min_length=1, max_length=500)


class Draft(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)
    title: str = Field(default="", max_length=79)
    tag: str = Field(default="", max_length=199)
    desc: str = Field(default="", max_length=DESC_LIMIT)
    desc_prefix: str = Field(default="", max_length=DESC_LIMIT)
    tid: int | None = Field(default=None, gt=0)
    copyright: int = Field(default=2, ge=1, le=2)
    no_reprint: bool = False
    only_self: bool = False
    cover: CoverKey = "youtube"
    season: SeasonTarget | None = None

    @field_validator("tag", mode="before")
    @classmethod
    def normalize_tags(cls, value):
        if isinstance(value, str):
            tags = (tag.strip() for tag in value.replace("，", ",").split(","))
            return ",".join(t for t in tags if t)
        return value

    @property
    def description(self):
        return "\n\n".join(part for part in (self.desc_prefix, self.desc) if part)

    @model_validator(mode="after")
    def check_description(self):
        if len(self.description) > DESC_LIMIT:
            raise ValueError("简介开头和正文合计不能超过 249 字。")
        return self

    def payload(self, job):
        title = self.title or job["title"].strip()
        if not title or len(title) >= 80:
            raise BiliError("请填写 1–79 字的稿件标题。")
        if not self.tag or not self.tid:
            raise BiliError("请填写标签并选择二级分区。")
        data = {"title": title, "tag": self.tag, "tid": self.tid, "copyright": self.copyright}
        if self.only_self:
            data["is_only_self"] = 1
        if self.description:
            data["desc"] = self.description
        if self.copyright == 2:
            data["source"] = job["url"]
        else:
            data["no_reprint"] = int(self.no_reprint)
        return data


async def plan(path, *, open_platform=True):
    """Inspect the actual export, including any extra height from hard subtitles."""
    try:
        size = path.stat().st_size
        if not path.is_file() or size == 0:
            raise BiliError("成片为空，请重新导出。")
        info = await probe(path)
        fps = float(Fraction(info.get("fps") or "0"))
    except (OSError, CommandError, ValueError, KeyError, ZeroDivisionError):
        raise BiliError("无法读取成片，请检查 MP4 和 FFprobe。") from None
    media = {
        "size": size,
        "duration": info["duration"],
        "width": info["w"],
        "height": info["h"],
        "soft": info["sub"],
    }
    if not open_platform:
        return media
    if size > MAX_SIZE:
        raise BiliError("成片超过开放平台 4 GB 限制，请重新导出。")
    if info["duration"] >= 5 * 3600:
        raise BiliError("B 站要求视频时长小于 5 小时。")
    if info["w"] > 4096 or info["h"] > 2160 or fps > 120:
        raise BiliError("成片超过 4096 × 2160 或 120 fps，请检查导出尺寸和帧率。")
    if info["channels"] > 2 or info["sample_rate"] > 48000 or info["audio_bps"] > 320000:
        raise BiliError("音轨超出 2 声道、48 kHz 或 320 kbps 的限制。")
    single = size <= SMALL_LIMIT
    return {
        **media,
        "utype": "1" if single else "0",
        "parts": 1 if single else (size + PART_SIZE - 1) // PART_SIZE,
    }


def required_string(data, key):
    value = data.get(key) if isinstance(data, dict) else None
    if not isinstance(value, str) or not value.strip():
        raise BiliError(f"B 站响应缺少有效的 {key}。")
    return value


async def stream_video(video, size, update):
    """Stream one fixed-length request. Only report 100% after the server confirms it."""
    sent = percent = 0
    while sent < size:
        block = await asyncio.to_thread(video.read, min(1024**2, size - sent))
        if not block:
            raise BiliError("读取成片不完整，已停止上传。")
        yield block
        sent += len(block)
        current = sent * 100 // size
        if percent < current < 100:
            percent = current
            update(sent)


ERRORS = {
    4002: "签名无效，请核对应用密钥",
    4003: "请求过期，请核对系统时间",
    4008: "请求内容校验失败",
    127001: "访问令牌无效，请重新授权",
    127007: "应用未获得 ARC_BASE 权限",
    127011: "账号未授权 ARC_BASE",
    127022: "上传令牌失效",
    123009: "分区不存在，请重新选择",
    123012: "标签不符合要求",
    123015: "短时间内已提交过同名视频，请先核对已有稿件",
    129004: "封面地址无效",
}


class Client:
    def __init__(self, http, credentials: Credentials):
        self.http = http
        self.credentials = credentials

    async def request(self, method, url, *, attempts=1, **kwargs):
        for attempt in range(attempts):
            try:
                res = await self.http.request(method, url, follow_redirects=False, **kwargs)
            except httpx.HTTPError:
                if attempt + 1 == attempts:
                    raise BiliError("无法连接 B 站或请求超时。") from None
            else:
                if res.is_success:
                    break
                if attempt + 1 == attempts or res.status_code < 500:
                    raise BiliError(f"B 站请求异常（HTTP {res.status_code}）。")
            await asyncio.sleep(2**attempt)
        try:
            reply = res.json()
        except ValueError:
            raise BiliError("B 站未返回 JSON。") from None
        if not isinstance(reply, dict) or type(reply.get("code")) is not int:
            raise BiliError("B 站返回的状态码无效。")
        code = reply["code"]
        if code:
            raise Rejected(f"{ERRORS.get(code, 'B 站请求失败')}（错误码 {code}）。")
        return reply.get("data")

    async def archive(self, method, path, data=None, **params):
        # Sign exactly the bytes sent, including an empty body on /video/complete.
        body = b"" if data is None else json.dumps(data, ensure_ascii=False).encode()
        return await self.request(
            method,
            ARCHIVE + path,
            params=params,
            content=body,
            headers=self.credentials.headers(body),
        )

    async def categories(self):
        groups = await self.archive("GET", "type/list")
        try:
            return [
                {"tid": child["id"], "label": f"{group['name']} · {child['name']}"}
                for group in groups
                for child in group.get("children") or []
                if child["parent"] == group["id"] and child["id"] > 0
            ]
        except (KeyError, AttributeError, TypeError):
            raise BiliError("无法解析 B 站分区列表。") from None

    async def review(self, resource_id):
        data = await self.archive("GET", "view", resource_id=resource_id)
        if required_string(data, "resource_id") != resource_id:
            raise BiliError("返回的稿件 ID 不匹配。")
        audit = data.get("addit_info")
        return {
            "status": required_string(audit, "state_desc"),
            "reason": str(audit.get("reject_reason") or ""),
        }

    async def upload(self, path, plan, update):
        single = plan["utype"] == "1"
        data = await self.archive("POST", "video/init", {"name": path.name, "utype": plan["utype"]})
        token = required_string(data, "upload_token")
        params = {"upload_token": token}
        size = plan["size"]
        sent = 0
        rate = TransferRate()

        def report(count):
            sample = rate.sample(count)
            update(
                sent=count, percent=count * 100 // size, **({"transfer": sample} if sample else {})
            )

        with path.open("rb") as video:
            if os.fstat(video.fileno()).st_size != size:
                raise BiliError("成片大小已变化，请重新检查。")
            for n in range(1, plan["parts"] + 1):
                length = size if single else min(PART_SIZE, size - sent)
                if single:
                    block = stream_video(video, length, report)
                else:
                    # Keep just the current part available for a safe same-number retry.
                    block = await asyncio.to_thread(video.read, length)
                    if len(block) != length:
                        raise BiliError("读取成片不完整，已停止上传。")
                # Only the upload token goes to openupos. Never forward account headers.
                await self.request(
                    "POST",
                    UPLOAD + ("upload" if single else "part/upload"),
                    headers={
                        "Content-Type": "application/octet-stream",
                        "Content-Length": str(length),
                    },
                    params=params if single else {**params, "part_number": n},
                    content=block,
                    attempts=1 if single else 3,
                )
                sent += length
                report(sent)
        if not single:
            update(state="merging")
            await self.archive("POST", "video/complete", **params)
        return token

    async def upload_cover(self, cover: Cover):
        # Bilibili excludes files from the signed body. Let HTTPX set the multipart boundary.
        headers = self.credentials.headers(b"")
        del headers["Content-Type"]
        try:
            data = await self.request(
                "POST",
                ARCHIVE + "cover/upload",
                headers=headers,
                files={"file": ("cover." + cover.format, cover.data, cover.mime)},
            )
            return required_string(data, "url")
        except BiliError as exc:
            raise BiliError(f"封面上传失败。{exc}") from None

    async def publish(self, path, payload, cover, update):
        media = await plan(path)
        if payload["tid"] not in {item["tid"] for item in await self.categories()}:
            raise BiliError("所选分区已不可用，请重新选择二级分区。")
        update(state="uploading_cover")
        payload["cover"] = await self.upload_cover(cover)
        update(state="uploading", percent=0)
        token = await self.upload(path, media, update)
        # This POST may create a public submission. Never retry on an ambiguous result.
        update(state="submitting")
        data = await self.archive("POST", "add-by-utoken", payload, upload_token=token)
        return required_string(data, "resource_id")
