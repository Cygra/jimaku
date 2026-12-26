import asyncio
import hashlib
import json
import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch

import httpx
from PIL import Image
from pydantic import ValidationError

from app import bilibili as bili
from app import covers
from app.config import JobSpec
from app.main import Queue, app

AUTH = bili.Credentials("local-client", "local-secret", "local-access")
DRAFT = {"tag": " 日语， 字幕, ", "tid": 21, "title": "测试标题"}
MEDIA = {
    "duration": 60,
    "w": 1920,
    "h": 1258,
    "fps": "30000/1001",
    "channels": 2,
    "sample_rate": 48000,
    "audio_bps": 128000,
    "sub": False,
}
TOKEN = "upload+test/=?"
COVER_URL = "https://archive.biliimg.com/bfs/archive/test.jpg"
COVER_PATH = "/arcopen/fn/archive/cover/upload"
YOUTUBE = "/vi/abcdefghijk/maxresdefault.jpg"
CATEGORIES = [{"id": 160, "name": "生活", "children": [{"id": 21, "name": "日常", "parent": 160}]}]


def picture(fmt="JPEG", size=(1280, 720)):
    with BytesIO() as buffer:
        Image.new("RGB", size, "green").save(buffer, fmt)
        return buffer.getvalue()


class DefinitionTests(unittest.TestCase):
    def test_sign_empty_body(self):
        with (
            patch("app.bilibili.uuid4", return_value="example-nonce"),
            patch("app.bilibili.time.time", return_value=1700000000),
        ):
            headers = AUTH.headers(b"")
        self.assertEqual(headers["x-bili-signature-version"], "2.0")
        self.assertEqual(headers["Access-Token"], "local-access")
        self.assertEqual(headers["x-bili-content-md5"], "d41d8cd98f00b204e9800998ecf8427e")
        # Independent openssl dgst -sha256 -hmac test vector, without trailing newline.
        self.assertEqual(
            headers["Authorization"],
            "449840e28d52c619bc8ebcdd1aaf2826e6bd2d476fd761be6dee6fb991451fec",
        )

    def test_metadata(self):
        draft = bili.Draft(**DRAFT, copyright=1, no_reprint=True)
        self.assertEqual(
            draft.payload({}),
            {"title": "测试标题", "tag": "日语,字幕", "tid": 21, "copyright": 1, "no_reprint": 1},
        )
        for invalid in (
            {"title": "名" * 80},
            {"tag": "文" * 200},
            {"desc": "字" * 250},
            {"tid": 0},
            {"copyright": 3},
            {"copyright": True},
            {"source": "arbitrary"},
            {"path": "/file"},
            {"cover": "../poster.jpg"},
            {"cover": COVER_URL},
            {"cover": "a" * 63},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValidationError):
                bili.Draft(**invalid)
        with self.assertRaises(bili.BiliError):
            bili.Draft(title="测试", tag=" ,，").payload({})


class PublicationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(bili.Credentials, "load", return_value=AUTH))
        self.queue = Queue(root)
        self.enterContext(patch.object(app.state, "queue", self.queue, create=True))
        self.job = self.queue.create(JobSpec(url="https://youtu.be/abcdefghijk"))
        self.base = "/api/jobs/" + self.job["id"]
        self.endpoint = self.base + "/bilibili"
        self.folder = root / self.job["id"]
        self.path = self.folder / "final.mp4"
        self.path.write_bytes(b"0123456789")
        self.queue.persist(self.job, status="done")
        self.api = await self.enterAsyncContext(
            httpx.AsyncClient(
                base_url="http://127.0.0.1:8765",
                transport=httpx.ASGITransport(app=app),
                headers={"X-Jimaku": "1"},
            )
        )
        self.probe = self.enterContext(patch("app.bilibili.probe", return_value=MEDIA))
        self.requests = []
        self.thumbnails = []
        self.original = picture()
        self.responses = {}
        client = httpx.AsyncClient
        self.enterContext(
            patch(
                "app.publication.httpx.AsyncClient",
                side_effect=lambda **kw: client(transport=httpx.MockTransport(self.handle), **kw),
            )
        )
        self.addAsyncCleanup(self.queue.publisher.close)

    def handle(self, req):
        if req.url.host == "i.ytimg.com":
            self.thumbnails.append(req)
            if override := self.responses.get(req.url.path):
                return override(req)
            return httpx.Response(200, content=self.original)
        self.requests.append(req)
        if override := self.responses.get(req.url.path):
            return override(req)
        data = {
            "/arcopen/fn/archive/type/list": CATEGORIES,
            COVER_PATH: {"url": COVER_URL},
            "/arcopen/fn/archive/video/init": {"upload_token": TOKEN},
            "/video/v2/upload": None,
            "/video/v2/part/upload": None,
            "/arcopen/fn/archive/video/complete": None,
            "/arcopen/fn/archive/add-by-utoken": {"resource_id": "BVtest"},
            "/arcopen/fn/archive/view": {
                "resource_id": "BVtest",
                "addit_info": {"state_desc": "审核中"},
            },
        }
        return httpx.Response(200, json={"code": 0, "data": data[req.url.path]})

    async def publish(self, mode="now", **draft):
        return await self.api.post(
            self.endpoint + "/publish",
            params={"mode": mode, "queued": self.job["queued"]},
            json={**DRAFT, **draft},
        )

    async def finish(self, expected):
        await asyncio.wait_for(asyncio.gather(*self.queue.publisher.tasks), timeout=3)
        state = self.job["bilibili"]
        self.assertEqual(state["state"], expected, state)
        self.assertEqual(self.job["status"], "done")
        for output in (
            (self.folder / "job.json").read_text(),
            (await self.api.get("/api/jobs")).text,
        ):
            for secret in (AUTH.client_id, AUTH.secret, AUTH.token, TOKEN):
                self.assertNotIn(secret, output)

    async def test_offline_preflight_and_save(self):
        self.queue.publisher.credentials = None
        result = (await self.api.get(self.endpoint)).json()
        self.assertFalse(result["configured"])
        self.assertEqual(result["media"]["height"], 1258)
        self.assertEqual(result["media"]["utype"], "1")
        draft = await self.api.post(self.endpoint + "/draft", json={"tag": "a，b"})
        self.assertEqual(draft.json()["draft"]["tag"], "a,b")
        restored = Queue(self.queue.root)
        restored.restore()
        self.assertEqual(restored.get(self.job["id"])["bilibili"], draft.json())
        self.assertEqual((await self.publish()).status_code, 409)
        self.assertEqual((await self.api.post("/api/bilibili/categories")).status_code, 409)
        self.assertFalse(self.requests)
        self.assertFalse(self.thumbnails)

    async def test_manual_materials_use_local_cover_and_movie_only(self):
        self.queue.publisher.credentials = None
        data = picture("PNG")
        key = covers.stage_custom(self.folder, covers.validate(data), None)
        path = self.endpoint + "/cover/" + key
        self.assertNotIn("content-disposition", (await self.api.get(path)).headers)
        result = await self.api.get(path)
        self.assertEqual(result.content, data)
        self.assertEqual(result.headers["Content-Type"], "image/png")
        with (
            patch("app.storage.sys.platform", "darwin"),
            patch("app.storage.asyncio.create_subprocess_exec") as reveal,
        ):
            reveal.return_value.wait = AsyncMock(return_value=0)
            endpoint = self.endpoint + "/reveal"
            self.assertEqual((await self.api.post(endpoint)).status_code, 200)
            self.queue.persist(self.job, status="running")
            self.assertEqual((await self.api.post(endpoint)).status_code, 409)
            reveal.assert_awaited_once_with("/usr/bin/open", "-R", str(self.path))
            for _ in range(2):
                self.assertEqual((await self.api.post(endpoint + "?cover=" + key)).status_code, 200)
            image = self.folder / f"cover-{key}.png"
            self.assertTrue(image.samefile(self.folder / f"cover-{key}"))
            reveal.assert_awaited_with("/usr/bin/open", "-R", str(image))
            covers.stage_custom(self.folder, covers.validate(self.original), None)
            self.assertFalse(image.exists())
            self.assertEqual(
                (await self.api.post(endpoint + "?cover=../job.json")).status_code, 422
            )
            self.assertEqual((await self.api.post(endpoint + "?cover=" + key)).status_code, 409)
            self.assertEqual(reveal.await_count, 3)
        self.assertFalse(self.requests)
        self.assertFalse(self.thumbnails)
        self.assertNotIn("bilibili", self.job)

    async def test_reveal_only_local_outputs_and_keep_inline_playback(self):
        endpoint = self.base + "/reveal"
        (self.folder / "zh.srt").touch()
        (self.folder / "audio.srt").symlink_to(self.path)
        with (
            patch("app.storage.sys.platform", "darwin"),
            patch("app.storage.asyncio.create_subprocess_exec") as reveal,
        ):
            reveal.return_value.wait = AsyncMock(return_value=0)
            for name in ("final.mp4", "zh.srt"):
                response = await self.api.post(endpoint, params={"filename": name})
                self.assertEqual(response.status_code, 200)
                reveal.assert_awaited_with("/usr/bin/open", "-R", str(self.folder / name))
            for name in ("job.json", "audio.srt", "audio.ass", "../final.mp4", "/etc/passwd"):
                response = await self.api.post(endpoint, params={"filename": name})
                self.assertEqual(response.status_code, 404)
            self.assertEqual(reveal.await_count, 2)
        video = await self.api.get(self.base + "/files/final.mp4", headers={"Range": "bytes=1-3"})
        self.assertEqual(video.status_code, 206)
        self.assertEqual(video.content, b"123")
        self.assertNotIn("content-disposition", video.headers)
        self.assertEqual((await self.api.get(self.base + "/files/zh.srt")).status_code, 404)

    async def test_youtube_poster_is_small_and_independent_of_publication(self):
        preview = "/vi/abcdefghijk/mqdefault.jpg"
        for data in (b"bad", picture(size=(120, 90)), picture(size=(320, 180))):
            self.responses[preview] = lambda req, data=data: httpx.Response(200, content=data)
            await covers.fetch_poster(self.folder, self.job["url"])
            self.assertEqual(self.queue.view(self.job)["poster"], data == picture(size=(320, 180)))
        self.assertEqual((await self.api.get(self.base + "/poster")).content, data)
        self.assertFalse((self.folder / "cover-youtube").exists())
        self.assertFalse(self.requests)

    async def test_original_preview_fallback_and_cache(self):
        self.responses[YOUTUBE] = lambda req: httpx.Response(200, content=picture(size=(120, 90)))
        endpoint = self.endpoint + "/cover/youtube"
        self.assertEqual((await self.api.post(endpoint)).json(), {"cover": "youtube"})
        preview = await self.api.get(endpoint)
        self.assertEqual(preview.headers["Content-Type"], "image/jpeg")
        self.assertEqual(preview.content, self.original)
        self.assertFalse(self.requests)
        self.assertEqual((await self.api.post(endpoint)).status_code, 200)
        await self.publish()
        await self.finish("submitted")
        self.assertEqual(
            [r.url.path for r in self.thumbnails], [YOUTUBE, "/vi/abcdefghijk/hq720.jpg"]
        )
        self.assertIn(self.original, self.requests[1].content)

    async def test_unavailable_original_never_uses_poster_or_submits_without_cover(self):
        (self.folder / "poster.jpg").write_bytes(self.original)
        self.responses[YOUTUBE] = lambda req: httpx.Response(302, headers={"Location": COVER_URL})
        self.responses["/vi/abcdefghijk/hq720.jpg"] = lambda req: httpx.Response(404)
        endpoint = self.endpoint + "/cover/youtube"
        self.assertEqual((await self.api.post(endpoint)).status_code, 502)
        self.assertEqual((await self.api.get(endpoint)).status_code, 404)
        await self.publish()
        await self.finish("failed")
        self.assertIn("YouTube", self.job["bilibili"]["error"])
        self.assertFalse(self.requests)
        self.responses.clear()
        self.assertEqual((await self.api.post(endpoint)).status_code, 200)

    async def test_original_cache_recovers_from_invalid_file(self):
        (self.folder / "cover-youtube").write_bytes(b"broken")
        endpoint = self.endpoint + "/cover/youtube"
        self.assertEqual((await self.api.post(endpoint)).status_code, 200)
        self.assertEqual((await self.api.get(endpoint)).content, self.original)
        self.assertEqual(len(self.thumbnails), 1)
        self.assertFalse(self.requests)

    async def test_manual_cover_preview_draft_restore_and_submission(self):
        endpoint = self.endpoint + "/cover/"
        png = picture("PNG", (960, 600))
        self.queue.publisher.credentials = None
        key = (await self.api.post(endpoint + "custom", content=png)).json()["cover"]
        self.assertEqual(key, hashlib.sha256(png).hexdigest())
        response = await self.api.post(self.endpoint + "/draft", json={**DRAFT, "cover": key})
        self.assertEqual(response.status_code, 200)
        # Previewing another file and closing the editor cannot change the saved selection.
        await self.api.post(endpoint + "custom", content=self.original)
        await self.api.post(endpoint + "custom", content=picture(size=(1200, 800)))
        self.assertEqual(len(list(self.folder.glob("cover-*"))), 2)
        restored = Queue(self.queue.root)
        restored.restore()
        self.assertEqual(restored.get(self.job["id"])["bilibili"]["draft"]["cover"], key)
        preview = await self.api.get(endpoint + key)
        self.assertEqual(preview.content, png)
        self.assertEqual(preview.headers["Content-Type"], "image/png")
        self.assertFalse(self.requests)
        self.queue.publisher.credentials = AUTH
        await self.publish(cover=key)
        await self.finish("submitted")
        self.assertFalse(self.thumbnails)
        self.assertIn(b"Content-Type: image/png", self.requests[1].content)
        self.assertIn(png, self.requests[1].content)
        self.assertEqual(json.loads(self.requests[-1].content)["cover"], COVER_URL)
        self.assertEqual((await self.api.post(endpoint + "custom", content=png)).status_code, 409)

    async def test_manual_cover_validation_and_job_isolation(self):
        endpoint = self.endpoint + "/cover/custom"
        for raw in (
            b"<svg/>",
            picture("GIF"),
            picture(size=(959, 720)),
            picture(size=(1280, 599)),
            self.original[:500],
            self.original + b"x" * covers.MAX_BYTES,
        ):
            response = await self.api.post(
                endpoint, content=raw, headers={"Content-Type": "image/jpeg"}
            )
            self.assertEqual(response.status_code, 422)
        self.assertFalse(list(self.folder.glob("cover-*")))
        key = (await self.api.post(endpoint, content=self.original)).json()["cover"]
        other = self.queue.create(JobSpec(url=self.job["url"]))
        base = "/api/jobs/" + other["id"] + "/bilibili"
        self.assertEqual((await self.api.get(base + "/cover/" + key)).status_code, 404)
        self.assertEqual(
            (await self.api.post(base + "/draft", json={"cover": key})).status_code, 422
        )
        self.assertEqual((await self.api.get(base + "/cover/job.json")).status_code, 422)
        (self.folder / f"cover-{key}").write_bytes(picture("PNG"))
        await self.publish(cover=key)
        await self.finish("failed")
        self.assertIn("封面", self.job["bilibili"]["error"])
        self.assertFalse(self.thumbnails)
        self.assertFalse(self.requests)

    async def test_cover_rejected_or_missing_url_stops_before_video_upload(self):
        for reply in ({"code": 129004}, {"code": 0, "data": {"url": ""}}):
            self.responses[COVER_PATH] = lambda req, reply=reply: httpx.Response(200, json=reply)
            await self.publish()
            await self.finish("failed")
            self.assertIn("封面", self.job["bilibili"]["error"])
            self.assertEqual(self.requests[-1].url.path, COVER_PATH)

    async def test_preflight_limits(self):
        for key, value in (
            ("h", 2161),
            ("duration", 18000),
            ("fps", "121/1"),
            ("channels", 6),
            ("sample_rate", 96000),
            ("audio_bps", 320001),
        ):
            self.probe.return_value = {**MEDIA, key: value}
            with self.subTest(key=key), self.assertRaises(bili.BiliError):
                await bili.plan(self.path)
        self.probe.return_value = MEDIA
        with patch.object(bili, "SMALL_LIMIT", 10):
            self.assertEqual((await bili.plan(self.path))["utype"], "1")
        with patch.object(bili, "MAX_SIZE", 9):
            with self.assertRaises(bili.BiliError):
                await bili.plan(self.path)
        self.path.unlink()
        response = await self.publish()
        self.assertEqual(response.status_code, 409)
        self.assertNotIn("bilibili", self.job)
        self.assertFalse(self.requests)

    async def test_media_cleanup_keeps_shared_files_and_draft(self):
        await self.api.post(self.endpoint + "/draft", json=DRAFT)
        source = self.folder / "source.mkv"
        source.write_bytes(b"original")
        other = self.queue.root / "shared.mkv"
        other.hardlink_to(source)
        for name in ["lines.json", "cover-youtube", "poster.jpg", "audio.srt", "source-info.json"]:
            (self.folder / name).write_bytes(b"kept")
        (self.folder / "fetch").mkdir()
        (self.folder / "fetch/video.part").write_bytes(b"incomplete")
        (self.folder / "speech.wav").symlink_to(other)
        endpoint = self.base + "/storage"
        inventory = (await self.api.get(endpoint)).json()
        self.assertEqual(inventory["groups"]["source"]["shared"], 8)
        self.assertEqual(inventory["groups"]["cache"]["size"], 10)
        payload = {"queued": self.job["queued"], "groups": ["source", "cache"]}
        result = (await self.api.post(endpoint, json=payload)).json()
        self.assertFalse(result["reusable"])
        self.assertTrue(result["editable"])
        self.assertIn("final.mp4", result["files"])
        self.assertFalse((self.folder / "fetch/video.part").exists())
        self.assertFalse(source.exists())
        self.assertEqual(other.read_bytes(), b"original")
        self.assertTrue((self.folder / "speech.wav").is_symlink())
        payload["groups"] = ["export"]
        result = (await self.api.post(endpoint, json=payload)).json()
        self.assertNotIn("final.mp4", result["files"])
        self.assertIn("audio.srt", result["files"])
        self.assertEqual(result["export_size"], 0)
        self.assertEqual(result["bilibili"]["state"], "draft")
        self.assertTrue(result["poster"])
        self.assertTrue((self.folder / "cover-youtube").is_file())
        self.assertIn("清理", (await self.api.get(self.endpoint)).json()["error"])
        self.assertEqual((await self.api.delete(self.base)).status_code, 200)
        self.assertFalse(self.folder.exists())
        self.assertEqual(other.read_bytes(), b"original")

    async def test_cleanup_rejects_paths_busy_and_stale_requests(self):
        endpoint = self.base + "/storage"
        payload = {"queued": self.job["queued"], "groups": ["export"]}
        for bad in ([], ["job.json"], ["../biliup/cookies.json"]):
            reply = await self.api.post(endpoint, json={**payload, "groups": bad})
            self.assertEqual(reply.status_code, 422)
        self.assertEqual((await self.api.delete(self.base + "?queued=0")).status_code, 409)
        reply = await self.api.post(endpoint, json={**payload, "queued": 0})
        self.assertEqual(reply.status_code, 409)
        for phase in ("waiting", "uploading", "submitting", "armed"):
            self.job["bilibili"] = {"state": phase}
            self.assertEqual((await self.api.post(endpoint, json=payload)).status_code, 409)
            self.assertEqual((await self.api.delete(self.base)).status_code, 409)
        self.assertTrue(self.path.is_file())

    async def test_single_upload_and_review(self):
        with self.assertLogs("httpx", level="INFO") as logs:
            self.assertEqual((await self.publish()).status_code, 202)
            await self.finish("submitted")
        self.assertNotIn("upload_token=", str(logs.output))
        self.assertEqual((await self.publish()).status_code, 409)
        review = await self.api.post(self.endpoint + "/review")
        self.assertEqual(review.json()["status"], "审核中")
        self.assertEqual(self.job["bilibili"]["review"], review.json())
        self.assertGreater(review.json()["at"], 0)
        types, cover, init, upload, submit, view = self.requests
        self.assertEqual(types.method, "GET")
        self.assertEqual(len(self.thumbnails), 1)
        thumbnail = self.thumbnails[0]
        self.assertEqual(str(thumbnail.url), "https://i.ytimg.com" + YOUTUBE)
        self.assertNotIn("Access-Token", thumbnail.headers)
        self.assertNotIn("Authorization", thumbnail.headers)
        self.assertEqual(cover.url.path, COVER_PATH)
        self.assertEqual(cover.method, "POST")
        self.assertTrue(cover.headers["Content-Type"].startswith("multipart/form-data; boundary="))
        self.assertIn(b'name="file"; filename="cover.jpeg"', cover.content)
        self.assertIn(b"Content-Type: image/jpeg", cover.content)
        self.assertIn(self.original, cover.content)
        self.assertEqual(json.loads(init.content), {"name": "final.mp4", "utype": "1"})
        self.assertEqual(upload.url.path, "/video/v2/upload")
        self.assertEqual(upload.content, self.path.read_bytes())
        self.assertEqual(upload.headers["Content-Type"], "application/octet-stream")
        self.assertEqual(upload.headers["Content-Length"], "10")
        self.assertNotIn("Transfer-Encoding", upload.headers)
        self.assertEqual(upload.url.host, "openupos.bilivideo.com")
        self.assertFalse(
            any(
                k.startswith("x-bili") or k in ("authorization", "access-token")
                for k in upload.headers
            )
        )
        self.assertEqual(upload.url.params["upload_token"], TOKEN)
        self.assertEqual(submit.url.params["upload_token"], TOKEN)
        self.assertEqual(
            json.loads(submit.content),
            {
                "tag": "日语,字幕",
                "tid": 21,
                "title": "测试标题",
                "copyright": 2,
                "source": "https://www.youtube.com/watch?v=abcdefghijk",
                "cover": COVER_URL,
            },
        )
        self.assertEqual(view.url.params["resource_id"], "BVtest")
        signed = [types, cover, init, submit, view]
        self.assertEqual(len({r.headers["x-bili-signature-nonce"] for r in signed}), 5)
        for r in signed:
            self.assertEqual(r.url.host, "member.bilibili.com")
            body = b"" if r is cover else r.content
            self.assertEqual(r.headers["x-bili-content-md5"], hashlib.md5(body).hexdigest())
            self.assertEqual(r.headers["Access-Token"], AUTH.token)

    def split(self):
        self.enterContext(patch.object(bili, "SMALL_LIMIT", 9))
        self.enterContext(patch.object(bili, "PART_SIZE", 4))

    async def test_failed_review_keeps_last_success_across_restart(self):
        await self.publish()
        await self.finish("submitted")
        endpoint = self.endpoint + "/review"
        result = (await self.api.post(endpoint)).json()
        self.responses["/arcopen/fn/archive/view"] = lambda req: httpx.Response(
            200, json={"code": 0, "data": {"resource_id": "different"}}
        )
        self.assertEqual((await self.api.post(endpoint)).status_code, 502)
        restored = Queue(self.queue.root)
        restored.restore()
        self.assertEqual(restored.get(self.job["id"])["bilibili"]["review"], result)

    async def test_open_platform_speed_counts_confirmed_parts(self):
        self.split()
        samples = []
        async with self.queue.publisher.client() as client:
            with patch("app.progress.time") as timer:
                timer.monotonic.side_effect = (0, 1, 3, 4)
                timer.time.return_value = 100
                await client.upload(
                    self.path,
                    {"size": 10, "parts": 3, "utype": "0"},
                    lambda **update: samples.append(update),
                )
        self.assertEqual([s["transfer"]["bps"] for s in samples if "transfer" in s], [4, 2, 2])
        self.assertEqual(samples[-1]["state"], "merging")

    async def test_parts_retry_only_the_failed_block(self):
        self.split()
        self.responses["/video/v2/part/upload"] = lambda req: httpx.Response(
            503 if len(self.requests) == 5 else 200, json={"code": 0}
        )
        with patch("app.bilibili.asyncio.sleep"):
            await self.publish()
            await self.finish("submitted")
        _, _, init, *parts, merge, submit = self.requests
        self.assertEqual(json.loads(init.content)["utype"], "0")
        self.assertEqual([p.content for p in parts], [b"0123", b"4567", b"4567", b"89"])
        self.assertEqual([p.url.params["part_number"] for p in parts], ["1", "2", "2", "3"])
        self.assertEqual(merge.url.path, "/arcopen/fn/archive/video/complete")
        self.assertEqual(merge.content, b"")
        self.assertEqual(merge.headers["Access-Token"], AUTH.token)
        self.assertEqual(merge.url.params["upload_token"], TOKEN)
        self.assertEqual(submit.url.path, "/arcopen/fn/archive/add-by-utoken")

    async def test_failed_part_or_merge_stops_submission(self):
        self.split()
        for path in ("/video/v2/part/upload", "/arcopen/fn/archive/video/complete"):
            self.responses = {
                path: lambda req: httpx.Response(200, json={"code": 127022, "message": TOKEN})
            }
            await self.publish()
            await self.finish("failed")
            self.assertEqual(self.requests[-1].url.path, path)
            self.assertIn("127022", self.job["bilibili"]["error"])

    async def test_category_must_be_second_level(self):
        await self.publish(tid=160)
        await self.finish("failed")
        self.assertEqual(len(self.requests), 1)

    async def test_invalid_reply_and_missing_resource_are_not_success(self):
        self.responses["/arcopen/fn/archive/video/init"] = lambda req: httpx.Response(
            200, json={"code": False, "data": {"upload_token": TOKEN}}
        )
        await self.publish()
        await self.finish("failed")
        self.assertEqual(len(self.requests), 3)
        self.responses = {
            "/arcopen/fn/archive/add-by-utoken": lambda req: httpx.Response(200, json={"code": 0})
        }
        await self.publish()
        await self.finish("unknown")
        self.assertEqual((await self.publish()).status_code, 409)

    async def test_stale_form_and_foreign_origin(self):
        endpoint = self.endpoint + "/publish?mode=now&queued=" + str(self.job["queued"])
        foreign = await self.api.post(
            endpoint, json=DRAFT, headers={"Origin": "https://example.com"}
        )
        self.assertEqual(foreign.status_code, 403)
        self.queue.persist(self.job, queued=self.job["queued"] + 1)
        self.assertEqual((await self.api.post(endpoint, json=DRAFT)).status_code, 409)
        self.assertFalse(self.requests)

    async def test_timeout_never_reposts(self):
        def timeout(req):
            raise httpx.ReadTimeout(str(req.url), request=req)

        self.responses["/arcopen/fn/archive/add-by-utoken"] = timeout
        await self.publish()
        await self.finish("unknown")
        self.assertEqual((await self.publish()).status_code, 409)
        self.assertEqual(
            (await self.api.post(self.endpoint + "/draft", json=DRAFT)).status_code, 409
        )
        self.assertEqual(len(self.requests), 5)
        self.assertTrue(self.path.exists())

    async def test_interruption_during_submit(self):
        self.queue.persist(self.job, bilibili={"state": "submitting", "draft": DRAFT})
        restored = Queue(self.queue.root)
        restored.restore()
        self.assertEqual(restored.get(self.job["id"])["bilibili"]["state"], "unknown")
        self.assertFalse(self.requests)

    async def test_interruption_during_cover_upload_allows_retry(self):
        self.queue.persist(self.job, bilibili={"state": "uploading_cover", "draft": DRAFT})
        self.assertEqual((await self.api.delete(self.base)).status_code, 409)
        self.assertEqual((await self.publish()).status_code, 409)
        restored = Queue(self.queue.root)
        restored.restore()
        self.assertEqual(restored.get(self.job["id"])["bilibili"]["state"], "failed")
        self.assertFalse(self.requests)

    async def test_auto_uses_new_export_and_locks_changes(self):
        self.queue.persist(self.job, status="queued")
        endpoint = self.endpoint + "/cover/custom"
        png = picture("PNG")
        key = (await self.api.post(endpoint, content=png)).json()["cover"]
        self.assertEqual((await self.publish()).status_code, 409)
        response = await self.publish("after_export", cover=key, desc_prefix="说明", desc="译文")
        self.assertEqual(response.status_code, 202)
        await self.api.post("/api/bilibili/template", json={"text": "新默认模板"})
        self.assertEqual((await self.api.post(endpoint, content=self.original)).status_code, 409)
        self.assertFalse(self.requests)

        async def export(*args):
            self.path.write_bytes(b"new")

        with patch("app.main.pipeline", side_effect=export):
            async with self.queue.publisher.slot:
                worker = asyncio.create_task(self.queue.worker())
                self.addCleanup(worker.cancel)
                await asyncio.wait_for(self.queue.todo.join(), timeout=3)
                self.assertEqual((await self.publish()).status_code, 409)
                self.assertEqual((await self.api.delete(self.base)).status_code, 409)
                (self.folder / "lines.json").write_text("[]")
                self.assertEqual(
                    (await self.api.post(self.base + "/render", json={"lines": []})).status_code,
                    409,
                )
            await self.finish("submitted")
            self.assertFalse(self.thumbnails)
            self.assertIn(png, self.requests[1].content)
            self.assertEqual(self.requests[3].content, b"new")
            submitted = json.loads(self.requests[4].content)
            self.assertEqual(submitted["desc"], "说明\n\n译文")
            self.assertNotIn("desc_prefix", submitted)
            self.queue.enqueue(self.job)
            await asyncio.wait_for(self.queue.todo.join(), timeout=3)
            self.assertEqual(len(self.requests), 5)

    async def test_automatic_submission_is_one_attempt_only(self):
        self.queue.persist(self.job, status="queued")
        await self.publish("after_export")
        self.assertEqual((await self.api.post(self.endpoint + "/disarm")).status_code, 200)
        self.assertEqual(self.job["bilibili"]["state"], "draft")
        await self.publish("after_export")
        self.queue.cancel(self.job["id"])
        self.assertEqual(self.job["bilibili"]["state"], "draft")
        self.queue.enqueue(self.job)
        await self.publish("after_export")
        restored = Queue(self.queue.root)
        restored.restore()
        self.assertEqual(restored.get(self.job["id"])["bilibili"]["state"], "draft")
        self.assertFalse(self.requests)

    async def test_failed_export_cannot_publish_the_previous_mp4(self):
        self.queue.persist(self.job, status="queued")
        await self.publish("after_export")
        with patch("app.main.pipeline", side_effect=RuntimeError("encode failed")):
            worker = asyncio.create_task(self.queue.worker())
            self.addCleanup(worker.cancel)
            await asyncio.wait_for(self.queue.todo.join(), timeout=3)
        self.assertTrue(self.path.exists())
        self.assertEqual(self.job["status"], "failed")
        self.assertEqual(self.job["bilibili"]["state"], "draft")
        self.assertEqual((await self.publish()).status_code, 409)
        self.assertFalse(self.requests)
