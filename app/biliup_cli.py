"""Personal Bilibili login and submission, isolated from the Open Platform client."""

import asyncio
import json
import re
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

from .bilibili import BiliError, Rejected, plan, required_string
from .biliup_runtime import Runtime, TransferError, TransferMeter
from .seasons import validate_target

ACTIVITIES = {
    "login": "正在扫码登录",
    "check": "正在验证账号",
    "precheck": "正在预检稿件",
    "publish": "正在投稿",
    "review": "正在查询审核状态",
    "delete": "正在删除稿件",
    "seasons": "正在处理合集",
    "categories": "正在读取投稿分区",
}


class Biliup:
    def __init__(self, root):
        self.runtime = Runtime(root)
        self.lock = asyncio.Lock()
        self.account = None
        self.session = None
        self.login_task = None
        self.qr_path = None
        self.error = ""
        self.activity = None

    def snapshot(self):
        return {
            "installed": self.runtime.installed,
            "saved": self.runtime.cookie.is_file(),
            "account": self.account,
            "session": self.session,
            "qr": self.qr_path is not None and self.qr_path.is_file(),
            "error": self.error,
            "activity": "login" if self.session else self.activity,
        }

    def available(self):
        if self.session:
            raise BiliError("正在扫码登录，请等待完成或取消扫码。")
        if self.lock.locked():
            raise BiliError(ACTIVITIES.get(self.activity, "账号正忙") + "，请稍后再试。")

    @asynccontextmanager
    async def using(self, activity):
        # Auto-publish can coincide with a short read from an open dialog.
        if activity != "publish" or self.session:
            self.available()
        async with self.lock:
            self.activity = activity
            try:
                yield
            finally:
                self.activity = None

    def start_login(self):
        self.available()
        self.runtime.prepare()
        self.error = ""
        self.session = uuid4().hex
        self.login_task = asyncio.create_task(self._login())
        return self.snapshot()

    async def _login(self):
        try:
            async with self.lock:
                with tempfile.TemporaryDirectory(dir=self.runtime.home) as temp:
                    folder = Path(temp)
                    self.qr_path = folder / "qrcode.png"
                    cookie = await self.runtime.login(folder)
                    self.qr_path = None
                    account = await self._verify(cookie)
                    # A failed switch must not overwrite a previously working login.
                    cookie.chmod(0o600)
                    cookie.replace(self.runtime.cookie)
                    self.account = account
        except BiliError as exc:
            self.error = str(exc)
        except OSError:
            self.error = "无法保存登录信息，请检查本地目录权限。"
        finally:
            self.qr_path = self.session = None

    async def cancel_login(self, session):
        if self.session and self.session == session:
            self.login_task.cancel()
            await asyncio.gather(self.login_task, return_exceptions=True)
            # A task cancelled before its first instruction never reaches its finally.
            if self.session == session:
                self.session = self.qr_path = None

    def qr(self, session):
        if self.session == session and self.qr_path:
            try:
                png = self.qr_path.read_bytes()
                if png.startswith(b"\x89PNG\r\n\x1a\n") and png.endswith(b"IEND\xaeB`\x82"):
                    return png
            except OSError:
                pass
        return None

    async def _verify(self, cookie, *, refresh=False):
        status = await self.runtime.command("auth", "status", cookie=cookie)
        if refresh and status.get("status") == "expired":
            await self.runtime.command("auth", "refresh", cookie=cookie, write=True)
            status = await self.runtime.command("auth", "status", cookie=cookie)
        uid = status.get("uid")
        if status.get("online_verified") is not True or status.get("logged_in") is not True:
            if status.get("status") in {"expired", "invalid", "invalid_json", "missing"}:
                raise BiliError("登录已失效，请重新扫码。")
            raise BiliError("未能在线核对 B 站账号，请检查网络后刷新。")
        if type(uid) is not int or uid <= 0:
            raise BiliError("无法核对 B 站 UID，请重新登录。")
        return {"uid": uid, "nickname": str(status.get("nickname") or "")[:80]}

    async def check(self):
        self.error = ""
        try:
            self.account = (
                await self._verify(self.runtime.cookie, refresh=True)
                if self.runtime.cookie.is_file()
                else None
            )
        except BiliError as exc:
            self.account = None
            self.error = str(exc)
            raise
        return self.snapshot()

    def require_uid(self, uid):
        if not (uid and self.account and uid == self.account["uid"]):
            raise BiliError("请检查投稿账号，登录对应的 UID 后再试。")

    def logout(self):
        self.available()
        self.runtime.cookie.unlink(missing_ok=True)
        self.account = None
        self.error = ""

    async def categories(self, uid):
        self.require_uid(uid)
        data = await self.runtime.command("video", "categories")
        try:
            items = [
                {"tid": item["id"], "label": f"{item['parent_name']} · {item['name']}"}
                for item in data["items"]
                if item["parent_id"] > 0 and type(item["id"]) is int and item["id"] > 0
            ]
        except (KeyError, TypeError):
            items = []
        if not items:
            raise BiliError("未取得二级分区，请刷新账号或稍后重试。")
        return items

    async def precheck(self, uid, path, payload, cover_path, config):
        await self.check()
        self.require_uid(uid)
        await plan(path, open_platform=False)
        if payload["tid"] not in {item["tid"] for item in await self.categories(uid)}:
            raise BiliError("所选分区已不可用，请重新选择二级分区。")
        config.write_text(json.dumps({**payload, "cover": str(cover_path)}, ensure_ascii=False))
        report = await self.runtime.command(
            "video", "precheck", "--online", "--config", config, path
        )
        if report.get("duplicate"):
            raise BiliError("检测到重复稿件，请在创作中心核对。")
        if report.get("valid") is not True or report.get("errors"):
            raise BiliError("稿件预检未通过，请检查标题、分区、标签、来源和成片。")

    async def transfer(self, uid, path, manifest, update):
        size = path.stat().st_size
        # The built-in speed probe only measures a short request. Bound the in-flight
        # volume and retry the file once on an independent route, never the publish.
        for attempt, (line, limit) in enumerate((("tx", 2), ("bda2", 1)), 1):
            if attempt > 1:
                await self.check()
                self.require_uid(uid)
                manifest.unlink(missing_ok=True)
            update(
                state="uploading",
                line=line,
                attempt=attempt,
                percent=0,
                sent=0,
                total=size,
                retransmitting=False,
            )
            try:
                return await self.runtime.command(
                    "video",
                    "upload-file",
                    "--line",
                    line,
                    "--limit",
                    limit,
                    "--chunk-size",
                    "2M",
                    "--output",
                    manifest,
                    path,
                    seconds=6 * 3600,
                    write=True,
                    meter=TransferMeter(size, update),
                )
            except TransferError as exc:
                if attempt == 2:
                    raise BiliError(
                        "成片在两条线路上均传输失败，尚未送审。请检查网络后重试。"
                    ) from exc

    async def run(self, uid, path, payload, cover, update=None, *, season=None):
        """Without an update callback this operation is strictly a preflight."""
        async with self.using("publish" if update else "precheck"):
            self.runtime.prepare()
            with tempfile.TemporaryDirectory(dir=self.runtime.home) as temp:
                folder = Path(temp)
                image = folder / f"cover.{cover.format}"
                config = folder / "studio.json"
                manifest = folder / "videos.json"
                image.write_bytes(cover.data)
                await self.precheck(uid, path, payload, image, config)
                if season:
                    await validate_target(self, uid, season)
                if update is None:
                    return
                update(state="uploading_cover")
                response = await self.runtime.command("video", "upload-cover", image, write=True)
                url = required_string(response, "cover_url")
                if not url.startswith(("http://", "https://")):
                    raise BiliError("封面上传未返回有效地址。")
                config.write_text(json.dumps({**payload, "cover": url}, ensure_ascii=False))
                uploaded = await self.transfer(uid, path, manifest, update)
                # biliup's --videos-json reads only the videos field. Check ownership ourselves.
                saved = json.loads(manifest.read_bytes())
                videos = saved.get("videos")
                if (
                    saved.get("account_mid") != uid
                    or uploaded.get("account_mid") != uid
                    or not isinstance(videos, list)
                    or len(videos) != 1
                    or videos != uploaded.get("videos")
                    or not required_string(videos[0], "filename")
                ):
                    raise BiliError("视频上传清单与当前账号或成片不匹配，已停止投稿。")
                update(state="merging", percent=100, sent=path.stat().st_size)
                await self.check()
                self.require_uid(uid)
                # From this boundary onwards even a broken pipe may mean Bilibili accepted it.
                update(state="submitting")
                result = await self.runtime.command(
                    "--yes",
                    "video",
                    "publish",
                    "--config",
                    config,
                    "--videos-json",
                    manifest,
                    seconds=150,
                    write=True,
                )
                bvid, aid = result.get("bvid"), result.get("aid")
                if (
                    result.get("submitted") is not True
                    or result.get("response", {}).get("code") != 0
                    or result.get("videos_count") != 1
                ):
                    raise BiliError("未能确认送审结果。")
                receipt = {}
                if isinstance(bvid, str) and re.fullmatch(r"BV[a-zA-Z0-9]{10}", bvid):
                    receipt["bvid"] = bvid
                if type(aid) is int and aid > 0:
                    receipt["aid"] = aid
                if not receipt:
                    raise BiliError("缺少有效的稿件号。")
                return receipt

    async def inspect(self, record):
        await self.check()
        self.require_uid(record["uid"])
        vid = record.get("bvid") or f"av{record['aid']}"
        data = await self.runtime.command("video", "status", vid)
        for key in ("bvid", "aid"):
            if key in record and data.get(key) != record[key]:
                raise BiliError("返回的稿件 ID 不匹配。")
        return data

    async def review(self, record):
        async with self.using("review"):
            data = await self.inspect(record)
            return {
                "status": required_string(data, "state_desc"),
                "reason": str(data.get("reject_reason") or ""),
            }

    async def delete(self, record, title):
        async with self.using("delete"):
            data = await self.inspect(record)
            aid = data.get("aid")
            if type(aid) is not int or aid <= 0 or not title or data.get("title") != title:
                raise BiliError("稿件标题或编号已变化，请到创作中心核对，未执行删除。")
            vid = record.get("bvid") or f"av{aid}"
            # Vid::Display formats an ID differently from the command-line input.
            target = f"bvid={vid}" if record.get("bvid") else f"aid={aid}"
            try:
                result = await self.runtime.command("--yes", "video", "delete", vid, write=True)
                if (
                    result.get("deleted") is True
                    and result.get("vid") == target
                    and result.get("aid") == aid
                    and isinstance(result.get("response"), dict)
                    and result["response"].get("code") == 0
                ):
                    return
            except Rejected:
                raise
            except BiliError:
                pass
            raise BiliError("无法确认删除结果，请前往 B 站创作中心核对，切勿重复操作。")
