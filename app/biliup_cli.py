"""Personal Bilibili login and submission, isolated from the Open Platform client."""

import asyncio
import json
import re
import tempfile
from pathlib import Path
from uuid import uuid4

from .bilibili import BiliError, plan, required_string
from .biliup_runtime import Runtime
from .seasons import validate_target


class Biliup:
    def __init__(self, root):
        self.runtime = Runtime(root)
        self.lock = asyncio.Lock()
        self.account = None
        self.session = None
        self.login_task = None
        self.qr_path = None
        self.error = ""

    def snapshot(self):
        return {
            "installed": self.runtime.installed,
            "saved": self.runtime.cookie.is_file(),
            "account": self.account,
            "session": self.session,
            "qr": self.qr_path is not None and self.qr_path.is_file(),
            "error": self.error,
        }

    def available(self):
        if self.session or self.lock.locked():
            raise BiliError("账号正在登录、验证或投稿中，请稍后再试。")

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
        self.account = None
        self.error = ""
        if self.runtime.cookie.is_file():
            self.account = await self._verify(self.runtime.cookie, refresh=True)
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

    async def run(self, uid, path, payload, cover, update=None, *, season=None):
        """Without an update callback this operation is strictly a preflight."""
        self.available()
        async with self.lock:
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
                update(state="uploading")
                uploaded = await self.runtime.command(
                    "video", "upload-file", "--output", manifest, path, seconds=6 * 3600, write=True
                )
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

    async def review(self, record):
        self.available()
        async with self.lock:
            await self.check()
            self.require_uid(record["uid"])
            vid = record.get("bvid") or f"av{record['aid']}"
            data = await self.runtime.command("video", "status", vid)
            for key in ("bvid", "aid"):
                if key in record and data.get(key) != record[key]:
                    raise BiliError("返回的稿件 ID 不匹配。")
            return {
                "status": required_string(data, "state_desc"),
                "reason": str(data.get("reject_reason") or ""),
            }
