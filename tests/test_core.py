import asyncio
import json
import os
import re
import shutil
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch

import httpx

from app import main
from app.config import JobSpec, Render, youtube_url
from app.pipeline import CommandError, encode, pipeline, probe, run
from app.subtitles import Cue, layout, parse_srt, split_text, srt, stamp, vtt
from app.translate import batch, checked, save, translate

URL = "https://youtu.be/abcdefghijk"


class SubtitleTests(unittest.TestCase):
    def test_keep_prices_and_names_on_one_page(self):
        for token in ["12,060", "4400日元", "４，０００円", "REBOO", "タイタニック"]:
            text = "这段字幕刚好中间有个" + token + "需要保持完整才能看懂"
            pages = split_text(text, 2)
            self.assertEqual("".join(pages), text)
            self.assertTrue(any(token in p for p in pages), pages)
        # Fall back to the usual width constraint for unbroken tokens.
        self.assertEqual(split_text("x" * 120, 3), ["x" * 40] * 3)

    def test_url_whitelist(self):
        expected = "https://www.youtube.com/watch?v=abcdefghijk"
        for link in (URL, expected + "&list=foo&t=10", "m.youtube.com/shorts/abcdefghijk?si=foo"):
            self.assertEqual(youtube_url(link), expected)
        for link in (
            "file:///etc/passwd",
            "youtube.com.evil.org/watch?v=abcdefghijk",
            "https://youtube.com@localhost/watch?v=abcdefghijk",
            URL + "/bad",
            "https://youtu.be/short",
            "youtube.com/playlist?list=x",
        ):
            with self.assertRaises(ValueError):
                youtube_url(link)

    def test_clamp_and_remove_echo(self):
        cues = parse_srt(
            """1
00:00:00,000 --> 00:00:03,000
本当にありがとうございました

2
00:00:03,000 --> 00:00:03,240
ありがとうございました

3
00:00:03,100 --> 00:00:09,300
あの
質問です
""",
            5,
        )
        self.assertEqual([(c.start, c.end) for c in cues], [(0, 3240), (3240, 5000)])
        self.assertEqual(parse_srt(srt(cues, "ja"), 5), cues)
        self.assertEqual(stamp(3600009, True), "1:00:00.00")
        with self.assertRaises(ValueError):
            parse_srt("", 120)

    def test_layout(self):
        c = Cue(0, 10000, "字幕を読みます。" * 18, "测试字幕分行。" * 15)
        for w, h in (
            (1920, 1080),
            (1440, 1080),
            (1080, 1080),
            (1080, 1440),
            (1080, 1920),
            (2520, 1080),
            (640, 360),
        ):
            ass, pad, pages = layout([c], w, h, "dual", "xl", "band")
            self.assertIn(f"PlayResY: {h + pad}", ass)
            self.assertGreater(len(pages), 1)
            self.assertEqual(pad % 2, 0)
            self.assertEqual("".join(p.ja for p in pages), c.ja)
            self.assertEqual("".join(p.zh for p in pages), c.zh)
            self.assertEqual([0] + [p.end for p in pages], [p.start for p in pages] + [10000])
            self.assertTrue(
                all(h < int(y) < h + pad for y in re.findall(r"\\pos\(\d+,(\d+)\)", ass))
            )

    def test_size_presets_for_creation_and_reexport(self):
        self.assertEqual(JobSpec(url=URL).size, "small")
        self.assertEqual(Render(lines=[]).size, "small")
        cue = Cue(0, 2000, "こんにちは", "你好")
        for size, zh, ja, band in [
            ("small", 45, 33, 116),
            ("normal", 53, 39, 136),
            ("large", 62, 46, 160),
            ("xl", 72, 53, 186),
        ]:
            with self.subTest(size=size):
                self.assertEqual(JobSpec(url=URL, size=size).size, size)
                self.assertEqual(Render(lines=[], size=size).size, size)
                ass, pad, _ = layout([cue], 1920, 1080, "dual", size, "band")
                self.assertEqual(pad, band)
                self.assertEqual(re.findall(r"\\fs(\d+)", ass), [str(zh), str(ja)])

    def test_single_language_and_markup(self):
        c = Cue(0, 2000, r"{\pos(1,1)}<b>", "你好")
        ass, pad, _ = layout([c], 1280, 720, "ja", "large", "top")
        self.assertEqual(pad, 0)
        self.assertNotIn("你好", ass)
        self.assertNotIn(r"\pos(1,1)", ass)
        self.assertIn("&lt;b&gt;", vtt([c], "ja"))
        self.assertIn("00:00:02.000", vtt([c], "ja"))


class TranslationTests(unittest.IsolatedAsyncioTestCase):
    def test_identity(self):
        for data in ({"1": ""}, {"2": "好"}, {"1": "好", "2": "多余"}, None):
            with self.assertRaises(ValueError):
                checked(data, {"1": "はい"})

    async def test_api_sends_only_numbered_lines_and_recovers(self):
        calls = []

        def handler(req):
            data = json.loads(req.content)
            calls.append(data)
            self.assertEqual(req.url.host, "api.deepseek.com")
            self.assertEqual(json.loads(data["messages"][1]["content"]), {"1": "はい"})
            answer = '{"1":"好的"}' if len(calls) > 1 else "{}"
            return httpx.Response(200, json={"choices": [{"message": {"content": answer}}]})

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            with (
                patch("app.config.key", return_value="test"),
                patch("app.translate.asyncio.sleep", new_callable=AsyncMock),
            ):
                self.assertEqual(await batch(client, {"1": "はい"}), {"1": "好的"})
        self.assertEqual(len(calls), 2)

    async def test_cached_batches(self):
        async def fake(_, lines):
            return dict.fromkeys(lines, "中文")

        with TemporaryDirectory() as root, patch("app.translate.batch", side_effect=fake) as api:
            cues = [Cue(i * 1000, i * 1000 + 900, f"はい{i}") for i in range(30)]
            await translate(cues, Path(root), lambda _: None)
            self.assertEqual(api.await_count, 2)
            cues[29].ja = "いいえ"
            await translate(cues, Path(root), lambda _: None)
            self.assertEqual(api.await_count, 3)

    async def test_no_key(self):
        with patch("app.config.key", return_value=""):
            with self.assertRaisesRegex(RuntimeError, "DEEPSEEK_API_KEY"):
                await batch(None, {"1": "はい"})


class JobTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    async def test_cancel_then_retry(self):
        q = main.Queue(self.root)
        spec = JobSpec(url=URL)
        queued = q.create(spec)
        q.cancel(queued["id"])
        self.assertEqual(queued["status"], "cancelled")
        q.enqueue(queued)
        started = asyncio.Event()

        async def hold(*args):
            started.set()
            await asyncio.sleep(120)

        with patch("app.main.pipeline", side_effect=hold) as mock:
            task = asyncio.create_task(q.worker())
            await asyncio.wait_for(started.wait(), 3)
            q.cancel(queued["id"])
            await asyncio.wait_for(q.todo.join(), 3)
            self.assertEqual(mock.await_count, 1)
            self.assertEqual(queued["status"], "cancelled")
            q.closing = True
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def test_restore(self):
        q = main.Queue(self.root)
        spec = JobSpec(url=URL)
        job = q.create(spec)
        other = q.create(spec)
        q.persist(job, status="running")
        q2 = main.Queue(self.root)
        q2.restore()
        self.assertEqual(q2.get(job["id"])["status"], "failed")
        self.assertEqual(q2.todo.get_nowait()[0], other["id"])

    async def test_actual_child_cancellation(self):
        done = asyncio.Event()
        task = asyncio.create_task(
            run(
                self.root,
                sys.executable,
                "-u",
                "-c",
                "import time;print('ready');time.sleep(90)",
                line=lambda _: done.set(),
            )
        )
        await asyncio.wait_for(done.wait(), 4)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await asyncio.wait_for(task, 5)

    async def test_front_door(self):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main.app), base_url="http://127.0.0.1:8765"
        ) as c:
            self.assertEqual((await c.post("/api/jobs", json={"url": URL})).status_code, 403)
            self.assertEqual(
                (
                    await c.post(
                        "/api/jobs",
                        json={"url": URL},
                        headers={"Origin": "https://example.com", "X-Jimaku": "1"},
                    )
                ).status_code,
                403,
            )
            self.assertEqual(
                (await c.get("/api/status", headers={"Host": "example.com"})).status_code, 400
            )
            self.assertEqual((await c.get("/.env")).status_code, 404)
            with patch("app.main.key", return_value="hidden-value"):
                self.assertNotIn("hidden-value", (await c.get("/api/status")).text)

    async def test_video_fallback(self):
        info = {"w": 640, "h": 360, "kbps": 650, "duration": 4, "video": "h264", "audio": "aac"}
        job = {"position": "bottom"}
        (self.root / "building.mp4").touch()
        with (
            patch("app.pipeline.run", side_effect=[CommandError("hardware"), None]) as cmd,
            patch("app.pipeline.probe", return_value=info),
        ):
            await encode(self.root, job, info, 0, job.update, lambda _: None)
        self.assertEqual(job["encoder"], "x264 高画质")
        self.assertIn("libx264", cmd.await_args.args)

    @unittest.skipUnless(
        os.getenv("JIMAKU_TEST_MKV"), "Set JIMAKU_TEST_MKV to a local H.264 + AAC Matroska clip"
    )
    async def test_cached_real_mux_and_burn(self):
        folder = self.root
        shutil.copyfile(os.environ["JIMAKU_TEST_MKV"], folder / "source.mkv")
        source = await probe(folder / "source.mkv")
        (folder / "poster.jpg").touch()
        (folder / "recognition.srt").touch()
        save(
            folder / "lines.json",
            json.dumps([{"start": 0, "end": 900, "ja": "朝です", "zh": "早上好"}]),
        )
        with (
            patch("app.pipeline.translate", side_effect=AssertionError),
            patch("app.pipeline.download", side_effect=AssertionError),
        ):
            for position in ("soft", "band", "top"):
                job = {"position": position, "size": "large", "language": "dual", "times": {}}
                await pipeline(folder, job, job.update)
                out = await probe(folder / "final.mp4")
                self.assertEqual(out["sub"], position == "soft")
                self.assertEqual(out["h"] > source["h"], position == "band")
                self.assertAlmostEqual(out["duration"], source["duration"], delta=0.3)
                if position == "soft":
                    self.assertEqual(job["encoder"], "直接封装")
                    self.assertIn("早上好", (folder / "preview.vtt").read_text())
