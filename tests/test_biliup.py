"""Exercise the CLI boundary without a Bilibili account or any network calls."""

import asyncio
import json
import os
import sys
import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx
from PIL import Image

from app import bilibili
from app.biliup_runtime import TransferError, TransferMeter
from app.config import JobSpec
from app.main import Queue, app

ONLINE = {"logged_in": True, "online_verified": True, "uid": 37, "nickname": "测试账号"}
DRAFT = {"title": "测试稿件", "tid": 21, "tag": "日语，字幕", "desc_prefix": "来源", "desc": "正文"}
MEDIA = {
    "duration": 2,
    "w": 1280,
    "h": 720,
    "fps": "25",
    "channels": 2,
    "sample_rate": 48000,
    "audio_bps": 128000,
    "sub": False,
}
BVID = "BV1xx411c7mD"
TARGET = {"uid": 37, "season_id": 11, "section_id": 101, "title": "日语", "section_title": "正片"}
SEASONS = "/api/biliup/seasons"
SECRET = "secret-that-must-not-leak"
# The test binary checks the actual PTY and argument list, then waits for a simulated scan.
LOGIN = r"""
import json, os, sys, time
from pathlib import Path
assert sys.argv[1] == "-u"
cookie = Path(sys.argv[2])
home = Path(os.environ["HOME"])
assert cookie.is_relative_to(home)
assert "DEEPSEEK_API_KEY" not in os.environ
args = sys.argv[3:]
if args == ["auth", "login", "--method", "qrcode"]:
    assert os.isatty(0) and Path.cwd() == cookie.parent and Path.cwd() != home
    Path("qrcode.png").write_bytes((home / "test.png").read_bytes())
    while not (home / "scan").exists():
        time.sleep(.02)
    cookie.write_text("secret-that-must-not-leak")
elif args == ["--json", "--read-only", "auth", "status"]:
    assert not os.isatty(0) and cookie.is_file()
    print(json.dumps({"success": True, "data": {
        "logged_in": True, "online_verified": not (home / "reject").exists(),
        "uid": 37, "nickname": "测试账号", "token": cookie.read_text()
    }}))
else:
    print(json.dumps({"success": False, "error": {"code": "NETWORK_ERROR",
                      "message": "secret-that-must-not-leak"}}))
    sys.exit(1)
"""


class PersonalTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(bilibili.Credentials, "load", return_value=None))
        self.queue = Queue(self.root)
        self.enterContext(patch.object(app.state, "queue", self.queue, create=True))
        self.api = await self.enterAsyncContext(
            httpx.AsyncClient(
                base_url="http://127.0.0.1:8765",
                transport=httpx.ASGITransport(app=app),
                headers={"X-Jimaku": "1"},
            )
        )
        self.cli = self.queue.publisher.biliup
        self.addAsyncCleanup(self.queue.publisher.close)
        run = self.cli.runtime
        run.binary = self.root / "fake-cli"
        run.binary.write_text(f"#!{sys.executable}\n" + LOGIN)
        run.binary.chmod(0o700)
        run.prepare()
        self.home = run.home
        pic = BytesIO()
        Image.new("RGB", (1280, 720), "white").save(pic, "PNG")
        self.picture = pic.getvalue()
        (self.home / "test.png").write_bytes(self.picture)
        self.enterContext(patch.dict(os.environ, DEEPSEEK_API_KEY=SECRET))
        self.enterContext(patch("app.bilibili.probe", return_value=MEDIA))
        self.job = self.queue.create(JobSpec(url="https://youtu.be/abcdefghijk"))
        self.queue.persist(self.job, status="done")
        self.folder = self.root / self.job["id"]
        (self.folder / "final.mp4").write_bytes(b"video")
        (self.folder / "cover-youtube").write_bytes(self.picture)
        self.endpoint = "/api/jobs/" + self.job["id"] + "/bilibili"
        self.calls = []
        self.replies = {}
        self.manifest_uid = 37

    async def start(self):
        response = await self.api.post("/api/biliup/login")
        self.assertEqual(response.status_code, 200)
        session = response.json()["session"]
        async with asyncio.timeout(5):
            while not self.cli.snapshot()["qr"]:
                self.assertIsNotNone(self.cli.session, self.cli.error)
                await asyncio.sleep(0.02)
        return session

    async def test_qr_login_uses_tty_and_exposes_only_account(self):
        self.assertEqual(
            (
                await self.api.post("/api/biliup/login", headers={"Origin": "https://foreign.test"})
            ).status_code,
            403,
        )
        session = await self.start()
        self.assertEqual((await self.api.post("/api/biliup/login")).status_code, 409)
        self.assertEqual((await self.api.post("/api/biliup/logout")).status_code, 409)
        path = "/api/biliup/qr/" + session
        self.assertEqual((await self.api.get(path + "stale")).status_code, 404)
        qr = await self.api.get(path)
        self.assertEqual(qr.headers["cache-control"], "no-store")
        self.assertEqual(qr.content, self.picture)
        (self.home / "scan").touch()
        await asyncio.wait_for(self.cli.login_task, 5)
        self.assertEqual((await self.api.get(path)).status_code, 404)
        status = (await self.api.get("/api/biliup")).json()
        self.assertEqual(status["account"], {"uid": 37, "nickname": "测试账号"})
        self.assertNotIn(SECRET, json.dumps(status))
        self.assertEqual(self.cli.runtime.cookie.stat().st_mode & 0o777, 0o600)
        self.assertFalse(list(self.home.rglob("qrcode.png")))
        self.cli.account = None
        checked = (await self.api.post("/api/biliup/check")).json()
        self.assertEqual(checked["account"], status["account"])
        self.assertFalse((await self.api.post("/api/biliup/logout")).json()["saved"])

    async def test_cancel_switch_and_rejected_scan_keep_original(self):
        self.cli.runtime.cookie.write_text("previous")
        session = await self.start()
        await self.api.post("/api/biliup/cancel?session=stale")
        self.assertEqual(session, self.cli.session)
        await self.api.post("/api/biliup/cancel?session=" + session)
        self.assertFalse(list(self.home.rglob("qrcode.png")))
        self.assertTrue(self.cli.login_task.done())
        await self.start()
        (self.home / "reject").touch()
        (self.home / "scan").touch()
        await asyncio.wait_for(self.cli.login_task, 5)
        self.assertTrue(self.cli.error)
        self.assertEqual(self.cli.runtime.cookie.read_text(), "previous")
        self.assertNotIn(SECRET, (await self.api.get("/api/biliup")).text)

    async def test_no_binary_and_command_errors(self):
        with self.assertRaises(bilibili.BiliError) as err:
            await self.cli.runtime.command("invalid")
        self.assertNotIn(SECRET, str(err.exception))
        self.cli.runtime.binary.unlink()
        self.assertFalse((await self.api.get("/api/biliup")).json()["installed"])
        self.assertEqual((await self.api.post("/api/biliup/login")).status_code, 409)
        self.assertEqual(
            (await self.api.post(self.endpoint + "/draft", json=DRAFT)).status_code, 200
        )

    async def test_expired_refresh_is_verified_and_network_errors_are_not_valid(self):
        self.cli.runtime.cookie.write_text(SECRET)
        with patch.object(
            self.cli.runtime,
            "command",
            side_effect=[
                {"status": "expired"},
                {"refreshed": True},
                ONLINE,
                {**ONLINE, "online_verified": False},
            ],
        ) as command:
            result = await self.api.post("/api/biliup/check")
            self.assertEqual(result.json()["account"]["uid"], 37)
            self.assertEqual(command.await_args_list[1].args, ("auth", "refresh"))
            self.assertTrue(command.await_args_list[1].kwargs["write"])
            self.assertEqual((await self.api.post("/api/biliup/check")).status_code, 409)
            self.assertEqual(command.await_count, 4)
            self.assertIsNone(self.cli.account)
            self.assertTrue(self.cli.runtime.cookie.is_file())

    def connect(self):
        self.cli.runtime.cookie.write_text(SECRET)
        self.cli.account = {"uid": 37, "nickname": "测试账号"}
        self.enterContext(patch.object(self.cli.runtime, "command", side_effect=self.simulate))
        self.episodes = [
            {"id": 81, "aid": 99, "title": "第一集", "extra": SECRET},
            {"id": 82, "aid": 98, "title": "第二集"},
        ]

    async def simulate(self, *args, **kwargs):
        self.calls.append(args)
        cmd = args[1] if args[0] != "--yes" else args[2]
        self.assertEqual(
            kwargs.get("write", False),
            cmd in {"upload-cover", "upload-file", "publish", "delete", "add", "remove", "sort"},
        )
        if cmd in self.replies:
            value = self.replies[cmd]
            if isinstance(value, Exception):
                raise value
            return value
        if cmd == "status" and args[0] == "auth":
            return ONLINE
        if cmd == "list":
            return [
                {
                    "season": {
                        "id": 11,
                        "title": "日语",
                        "mid": 37,
                        "captcha_token": SECRET,
                        "ep_num": 0,
                    },
                    "sections": {
                        "sections": [
                            {
                                "id": 101,
                                "seasonId": 11,
                                "title": "正片",
                                "epCount": len(self.episodes),
                            },
                            {"id": 102, "seasonId": 11, "title": "花絮", "epCount": 0},
                        ]
                    },
                }
            ]
        if cmd == "sections":
            self.assertEqual(args, ("season", "sections", 11))
            return {
                "season": {"id": 11, "title": "日语", "mid": 37, "captcha_token": SECRET},
                "sections": [
                    {
                        "section": {"id": 101, "seasonId": 11, "title": "正片"},
                        "episodes": self.episodes,
                    }
                ],
            }
        if cmd == "add":
            self.assertEqual(args, ("season", "add", 101, "--vid", BVID))
            self.episodes.append({"id": 83, "aid": 42, "bvid": BVID, "title": "第三集"})
            return {"section_id": 101}
        if cmd == "remove":
            self.assertEqual(args, ("--yes", "season", "remove", 81))
            self.episodes = [e for e in self.episodes if e["id"] != 81]
            return {"episode_id": 81}
        if cmd == "sort":
            self.assertEqual(args, ("season", "sort", 101, 82, 81, "--season-id", 11))
            self.episodes.reverse()
            return {"section_id": 101}
        if cmd == "categories":
            return {
                "items": [
                    {"id": 21, "name": "日常", "parent_id": 160, "parent_name": "生活"},
                    {"id": 160, "name": "生活", "parent_id": 0},
                ]
            }
        if cmd == "precheck":
            self.assertIn("--online", args)
            self.assertEqual(args[-1], self.folder / "final.mp4")
            self.config = json.loads(args[args.index("--config") + 1].read_bytes())
            self.assertEqual(
                await asyncio.to_thread(Path(self.config["cover"]).read_bytes), self.picture
            )
            return {"valid": True, "errors": [], "duplicate": None}
        if cmd == "upload-cover":
            return {"cover_url": "https://archive.biliimg.com/test.jpg"}
        if cmd == "upload-file":
            self.assertEqual(args[args.index("--chunk-size") + 1], "2M")
            kwargs["meter"].feed(b"3 B/5 B")
            self.assertEqual(self.job["bilibili"]["percent"], 60)
            data = {"account_mid": self.manifest_uid, "videos": [{"filename": "uploaded"}]}
            args[args.index("--output") + 1].write_text(json.dumps(data))
            return data
        if cmd == "publish":
            self.assertEqual(args[:3], ("--yes", "video", "publish"))
            self.assertEqual(self.job["bilibili"]["state"], "submitting")
            self.assertEqual(
                json.loads(args[args.index("--videos-json") + 1].read_bytes())["account_mid"], 37
            )
            config = json.loads(args[args.index("--config") + 1].read_bytes())
            self.assertEqual(
                config, {**self.config, "cover": "https://archive.biliimg.com/test.jpg"}
            )
            return {
                "submitted": True,
                "response": {"code": 0},
                "videos_count": 1,
                "bvid": BVID,
                "aid": 42,
                "ignored": SECRET,
            }
        if cmd == "status":
            return {"bvid": BVID, "aid": 42, "state_desc": "审核中", "title": DRAFT["title"]}
        self.fail(f"unexpected command {args}")

    async def post(self, op="publish", mode="now", uid=37, **changes):
        return await self.api.post(
            self.endpoint + "/" + op,
            params={"mode": mode, "queued": self.job["queued"], "provider": "biliup", "uid": uid},
            json={**DRAFT, **changes},
        )

    async def finish(self, expected):
        await asyncio.wait_for(asyncio.gather(*self.queue.publisher.tasks), 3)
        record = self.job["bilibili"]
        self.assertEqual(record["state"], expected, record)
        self.assertNotIn(SECRET, (self.folder / "job.json").read_text())
        self.assertEqual(self.job["status"], "done")
        return record

    async def test_precheck_never_uploads_or_changes_draft(self):
        self.connect()
        self.assertEqual((await self.post("precheck")).json(), {"valid": True})
        self.assertEqual([a[1] for a in self.calls], ["status", "categories", "precheck"])
        self.assertNotIn("bilibili", self.job)
        self.assertEqual(self.config["copyright"], 2)
        self.assertEqual(self.config["source"], self.job["url"])
        self.assertEqual(self.config["tag"], "日语,字幕")
        self.assertEqual(self.config["desc"], "来源\n\n正文")
        self.assertFalse(await asyncio.to_thread(Path(self.config["cover"]).exists))
        self.assertEqual((await self.post("precheck", tid=160)).status_code, 422)
        self.assertEqual(
            (await self.post("precheck", copyright=1, no_reprint=True)).status_code, 200
        )
        self.assertNotIn("source", self.config)
        self.assertEqual(self.config["no_reprint"], 1)

    async def edit_season(self, action, **data):
        return await self.api.post(
            SEASONS + "/11/edit", json={"uid": 37, "section_id": 101, "action": action, **data}
        )

    async def test_season_catalog_detail_and_verified_edits(self):
        self.connect()
        catalog = await self.api.post(SEASONS + "/catalog?uid=37")
        self.assertNotIn(SECRET, catalog.text)
        self.assertEqual([p["count"] for p in catalog.json()[0]["sections"]], [2, 0])
        self.assertEqual((await self.api.post(SEASONS + "/11?uid=5")).status_code, 409)
        detail = await self.api.post(SEASONS + "/11?uid=37")
        self.assertNotIn(SECRET, detail.text)
        self.assertEqual(detail.json()["sections"][0]["episodes"][0]["aid"], 99)
        result = await self.edit_season("sort", previous=[81, 82], order=[82, 81])
        self.assertEqual(result.json()["sections"][0]["episodes"][0]["id"], 82)
        result = await self.edit_season("remove", episode_id=81)
        self.assertEqual(len(result.json()["sections"][0]["episodes"]), 1)
        self.assertEqual((await self.edit_season("add", vids=[BVID])).status_code, 200)
        self.assertEqual((await self.edit_season("add", vids=[BVID])).status_code, 409)
        self.assertEqual(sum("add" in args for args in self.calls), 1)

    async def test_season_stale_or_invalid_edits_never_write(self):
        self.connect()
        for action, body in (
            ("sort", {"previous": [82, 81], "order": [81, 82]}),
            ("sort", {"previous": [81, 82], "order": [81, 81]}),
            ("remove", {"episode_id": 99}),  # aid is not episode_id
            ("remove", {"episode_id": 81, "section_id": 404}),
            ("add", {"vids": ["av99"]}),
            ("add", {"vids": [BVID, BVID]}),
            ("add", {"vids": ["--yes"]}),
            ("add", {"vids": [BVID], "uid": 39}),
        ):
            self.assertIn((await self.edit_season(action, **body)).status_code, (409, 422))
        self.assertTrue(all(a[1] in ("sections", "status") for a in self.calls))
        self.replies["remove"] = {"episode_id": 81}
        stale = await self.edit_season("remove", episode_id=81)
        self.assertEqual(stale.status_code, 409)
        self.assertIn("刷新核对", stale.text)

    async def test_season_draft_and_target_validation_before_upload(self):
        self.connect()
        draft = await self.post("draft", season=TARGET)
        self.assertEqual(draft.json()["draft"]["season"], TARGET)
        self.assertEqual((await self.post("precheck", season=TARGET)).status_code, 200)
        self.assertNotIn("season", self.config)
        self.assertEqual((await self.post(season={**TARGET, "uid": 51})).status_code, 409)
        await self.post(season={**TARGET, "section_id": 404})
        await self.finish("failed")
        self.assertNotIn("upload-cover", str(self.calls))
        self.assertNotIn("add", str(self.calls))

    async def test_pending_season_survives_restart_without_reposting(self):
        self.connect()
        self.replies["add"] = bilibili.BiliError("审核中")
        await self.post(season=TARGET)
        record = await self.finish("submitted")
        self.assertEqual(record["season_state"], "pending")
        self.assertEqual(record["bvid"], BVID)
        self.assertEqual((await self.post()).status_code, 409)
        self.queue.publisher.update(self.job, season_state="adding")
        self.queue.restore()
        self.job = self.queue.get(self.job["id"])
        self.assertEqual(self.job["bilibili"]["season_state"], "pending")
        del self.replies["add"]
        retry = await self.api.post(self.endpoint + "/season")
        self.assertEqual(retry.json()["season_state"], "joined")
        self.assertEqual((await self.api.post(self.endpoint + "/season")).status_code, 409)
        self.assertEqual(sum("publish" in a for a in self.calls), 1)

    async def test_already_joined_is_idempotent(self):
        self.connect()
        self.episodes.append({"id": 83, "aid": 42, "bvid": BVID, "title": "第三集"})
        await self.post(season=TARGET)
        record = await self.finish("submitted")
        self.assertEqual(record["season_state"], "joined")
        self.assertFalse(any("add" in a for a in self.calls))

    async def test_split_submission_and_review(self):
        self.connect()
        self.assertEqual((await self.post(uid=66)).status_code, 409)
        self.assertEqual((await self.post()).status_code, 202)
        result = await self.finish("submitted")
        self.assertEqual(result["bvid"], BVID)
        self.assertEqual(result["uid"], 37)
        self.assertEqual(
            [a[1] for a in self.calls[:-1]],
            ["status", "categories", "precheck", "upload-cover", "upload-file", "status"],
        )
        self.assertEqual((await self.post()).status_code, 409)
        review = await self.api.post(self.endpoint + "/review")
        self.assertEqual(review.json()["status"], "审核中")
        self.assertEqual(self.job["bilibili"]["review"], review.json())
        self.assertEqual(self.calls[-1], ("video", "status", BVID))

    async def test_armed_export_cannot_use_another_account(self):
        self.connect()
        self.queue.persist(self.job, status="running")
        self.assertEqual((await self.post(mode="after_export")).status_code, 202)
        self.replies["status"] = {**ONLINE, "uid": 89}
        self.queue.persist(self.job, status="done")
        self.queue.publisher.start(self.job)
        await self.finish("failed")
        self.assertEqual(self.calls, [("auth", "status")])

    async def test_invalid_precheck_or_cover_blocks_upload(self):
        self.connect()
        for invalid in ({"valid": False}, {"valid": True, "duplicate": {"aid": 42}}):
            self.replies["precheck"] = invalid
            await self.post()
            await self.finish("failed")
        self.assertNotIn("upload-cover", str(self.calls))
        self.replies = {"upload-cover": {}}
        await self.post()
        await self.finish("failed")
        self.assertNotIn("upload-file", str(self.calls))

    async def test_foreign_upload_manifest_never_reaches_submit(self):
        self.connect()
        self.manifest_uid = 38
        await self.post()
        result = await self.finish("failed")
        self.assertIn("清单", result["error"])
        self.assertEqual(self.calls[-1][:2], ("video", "upload-file"))
        self.assertNotIn("--yes", str(self.calls))

    async def test_timeout_during_submit_is_never_retried(self):
        self.connect()
        self.replies["publish"] = bilibili.BiliError("biliup 执行超时。")
        await self.post()
        await self.finish("unknown")
        restored = Queue(self.root)
        restored.restore()
        self.assertEqual(restored.get(self.job["id"])["bilibili"]["state"], "unknown")
        self.assertEqual((await self.post()).status_code, 409)
        self.assertEqual(sum("publish" in a for a in self.calls), 1)

    async def test_ambiguous_receipt_locks_all_channels(self):
        self.connect()
        self.replies["publish"] = {
            "submitted": True,
            "bvid": "-",
            "videos_count": 1,
            "response": {"code": 0},
        }
        await self.post()
        await self.finish("unknown")
        self.assertEqual((await self.post()).status_code, 409)
        self.assertEqual(
            (await self.api.post(self.endpoint + "/draft", json=DRAFT)).status_code, 409
        )
        self.assertEqual(sum("publish" in a for a in self.calls), 1)

    async def test_network_retry_is_limited_to_file_and_logs_steps(self):
        self.connect()

        async def fail_first(*args, **kwargs):
            if "upload-file" in args and "tx" in args:
                self.calls.append(args)
                self.assertEqual(self.cli.snapshot()["activity"], "publish")
                raise TransferError("timeout")
            return await self.simulate(*args, **kwargs)

        self.cli.runtime.command.side_effect = fail_first
        await self.post(only_self=True)
        record = await self.finish("submitted")
        self.assertEqual(self.config["is_only_self"], 1)
        self.assertEqual(record["percent"], 100)
        self.assertEqual([e["line"] for e in record["events"] if "line" in e], ["tx", "bda2"])
        self.assertEqual(sum("publish" in a for a in self.calls), 1)
        self.assertEqual(sum("upload-cover" in a for a in self.calls), 1)
        self.assertIsNone(self.cli.snapshot()["activity"])

    async def test_transfer_failure_never_reaches_publish(self):
        self.connect()
        self.replies["upload-file"] = TransferError("unavailable")
        await self.post()
        record = await self.finish("failed")
        self.assertEqual(record["failed_at"], "uploading")
        self.assertEqual(record["attempt"], 2)
        self.assertEqual(sum("upload-file" in a for a in self.calls), 2)
        self.assertFalse(any("publish" in a for a in self.calls))

    async def test_account_activity_is_not_an_auth_failure(self):
        self.connect()
        async with self.cli.using("publish"):
            snapshot = (await self.api.get("/api/biliup")).json()
            self.assertEqual(snapshot["activity"], "publish")
            self.assertEqual(snapshot["account"]["uid"], 37)
            self.assertEqual(snapshot["error"], "")
            result = await self.api.post("/api/biliup/check")
            self.assertEqual(result.status_code, 409)
            self.assertIn("正在投稿", result.text)
            self.assertNotIn("登录", result.text)

    async def test_delete_bound_to_known_submission_and_verified_account(self):
        self.connect()
        endpoint = self.endpoint + "/delete?uid=37"
        args = {"confirm": BVID}
        self.assertEqual((await self.api.post(endpoint, json=args)).status_code, 409)
        await self.post()
        await self.finish("submitted")
        wrong = await self.api.post(endpoint, json={"confirm": "av42"})
        self.assertEqual(wrong.status_code, 409)
        self.replies["status"] = {**ONLINE, "uid": 38}
        self.assertEqual((await self.api.post(endpoint, json=args)).status_code, 409)
        del self.replies["status"]
        self.job["bilibili"]["draft"]["title"] = "different"
        self.assertEqual((await self.api.post(endpoint, json=args)).status_code, 409)
        self.job["bilibili"]["draft"]["title"] = DRAFT["title"]
        self.assertFalse(any("delete" in a for a in self.calls))
        receipt = {"deleted": True, "vid": "bvid=" + BVID, "aid": 42, "response": {"code": 0}}
        self.replies["delete"] = {**receipt, "aid": 99}
        self.assertEqual((await self.api.post(endpoint, json=args)).status_code, 409)
        self.assertEqual(self.job["bilibili"]["state"], "submitted")
        self.replies["delete"] = receipt
        self.assertEqual((await self.api.post(endpoint, json=args)).json()["state"], "deleted")
        self.assertEqual(self.calls[-1], ("--yes", "video", "delete", BVID))
        self.assertTrue((self.folder / "final.mp4").exists())
        self.assertEqual((await self.api.post(endpoint, json=args)).status_code, 409)

    async def test_verification_required_is_sanitized(self):
        error = {"code": "UPSTREAM_ERROR", "message": "code=340022 " + SECRET}
        raw = json.dumps({"success": False, "error": error}).encode()
        with patch.object(self.cli.runtime, "_run", return_value=(6, raw)):
            with self.assertRaisesRegex(bilibili.Rejected, "340022") as raised:
                await self.cli.runtime.command("--yes", "video", "delete", BVID, write=True)
            self.assertNotIn(SECRET, str(raised.exception))

    async def test_upload_speed_counts_retransmitted_bytes(self):
        values = []
        with patch("app.progress.time") as timer:
            timer.monotonic.side_effect = (0, 1, 3)
            timer.time.return_value = 100
            meter = TransferMeter(2 * 1024**2, lambda **changes: values.append(changes))
            meter.feed(b"1.00 MiB/2.00 MiB")
            meter.feed(b"2.50 MiB/2.00 MiB")
        self.assertEqual([v["transfer"]["bps"] for v in values], [1024**2, 768 * 1024])
        self.assertTrue(values[-1]["retransmitting"])
        self.assertEqual(values[-1]["sent"], 2 * 1024**2)

    async def test_upload_terminal_progress_is_bounded(self):
        values = []
        meter = TransferMeter(2 * 1024**2, lambda **changes: values.append(changes))
        meter.feed(b"noise 512.00 Ki")
        meter.feed(b"B/2.00 MiB")
        self.assertEqual(values[-1]["percent"], 25)
        meter.feed(b" 2.52 MiB/2.00 MiB")
        self.assertEqual(values[-1], {"percent": 99, "sent": 2 * 1024**2, "retransmitting": True})
        self.cli.runtime.binary.write_text(f"""#!{sys.executable}
import os, time
assert os.isatty(2) and not os.isatty(1)
os.write(2,b'1.00 MiB/2.00 MiB')
time.sleep(.05)
print('{{"success":true,"data":{{}}}}')
""")
        meter = TransferMeter(2 * 1024**2, lambda **changes: values.append(changes))
        await self.cli.runtime.command("video", "upload-file", meter=meter, write=True)
        self.assertEqual(values[-1]["percent"], 50)


class NativeTests(unittest.IsolatedAsyncioTestCase):
    async def test_local_cli_contract(self):
        """Optional smoke test against the real CLI. No account, network or submission."""
        from app.biliup_runtime import Runtime

        folder = Path(self.enterContext(TemporaryDirectory()))
        runtime = Runtime(folder)
        if not runtime.installed:
            self.skipTest("Install the optional biliup CLI to test its JSON protocol")
        deletion = await runtime.command("--dry-run", "video", "delete", BVID)
        self.assertEqual(deletion["preview"]["vid"], "bvid=" + BVID)
        offline = await runtime.command("auth", "status", "--offline")
        self.assertFalse(offline["logged_in"])
        video = folder / "本机测试 final.mp4"
        video.write_bytes(b"offline test")
        config = folder / "draft.json"
        payload = bilibili.Draft(**DRAFT).payload({"url": "https://youtu.be/abcdefghijk"})
        config.write_text(json.dumps(payload, ensure_ascii=False))
        report = await runtime.command("video", "precheck", "--config", config, video)
        self.assertTrue(report["valid"])
        manifest = folder / "videos.json"
        cover = folder / "cover.png"
        Image.new("RGB", (1280, 720), "white").save(cover)
        for name, args in (
            ("upload-cover", [cover]),
            ("upload-file", ["--output", manifest, video]),
        ):
            preview = await runtime.command("--dry-run", "video", name, *args)
            self.assertTrue(preview["dry_run"])
            self.assertEqual(preview["action"], f"video.{name}")
        self.assertFalse(manifest.exists())
        manifest.write_text(
            json.dumps({"videos": [{"filename": "offline", "title": "test", "desc": ""}]})
        )
        preview = await runtime.command(
            "--dry-run", "video", "publish", "--config", config, "--videos-json", manifest
        )
        self.assertTrue(preview["dry_run"])
        self.assertEqual(preview["action"], "video.publish")
        for field, value in payload.items():
            self.assertEqual(preview["preview"]["studio"][field], value)
        for args in (
            ("add", 101, "--vid", BVID, "--vid", "av12345"),
            ("remove", 81),
            ("sort", 101, 82, 81, "--season-id", 11),
        ):
            preview = await runtime.command("--dry-run", "season", *args)
            self.assertTrue(preview["dry_run"])
            self.assertEqual(preview["action"], "season." + args[0])
