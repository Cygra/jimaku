import asyncio
import json
import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi import HTTPException

from app.config import JobSpec
from app.main import Queue
from app.pipeline import CommandError, encode, prepare
from app.progress import Progress
from app.subtitles import Cue, srt, stamp
from app.translate import BATCH_SIZE


class ParallelTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        (self.folder / "poster.jpg").touch()
        self.job = {
            **JobSpec(url="https://youtu.be/abcdefghijk", model="small").model_dump(),
            "times": {},
        }
        self.meter = Progress(self.job, self.job.update)
        self.info = {
            "w": 1920,
            "h": 1080,
            "kbps": 2900,
            "duration": 120,
            "video": "h264",
            "audio": "aac",
        }
        fake_probe = patch("app.pipeline.probe", return_value=self.info)
        fake_probe.start()
        self.addCleanup(fake_probe.stop)
        models = patch("app.pipeline.MODELS", {"small": self.folder / "poster.jpg"})
        models.start()
        self.addCleanup(models.stop)

    async def prepare(self):
        return await asyncio.wait_for(prepare(self.folder, self.job, self.meter), 5)

    def test_encode_eta_uses_fractional_position_and_current_attempt_only(self):
        with patch("app.progress.time") as timer:
            timer.time.return_value = 1000
            timer.monotonic.return_value = self.meter.origin + 200
            with self.meter.stage("encode") as progress:
                progress(0)
                self.assertIsNone(self.job["encode_eta"])
                timer.monotonic.return_value += 3
                progress(0.005)
                self.assertEqual(self.job["active"], {"encode": 0})
                self.assertAlmostEqual(self.job["encode_eta"], 1597)
                timer.monotonic.return_value += 27
                progress(0.25)
                self.assertAlmostEqual(self.job["encode_eta"], 1090)
                progress(0)
                self.assertIsNone(self.job["encode_eta"])
                timer.monotonic.return_value += 10
                progress(0.5)
                self.assertAlmostEqual(self.job["encode_eta"], 1010)
            self.assertIsNone(self.job["encode_eta"])
            self.assertEqual(self.job["times"]["encode"], 40)

    def audio_event(self, tmp, line):
        audio = tmp / "video.f140.m4a"
        audio.write_bytes(b"track")
        line('DL none finished "video.f140.m4a" 100.0%')
        audio.unlink()  # yt-dlp deletes the component after merging.

    async def test_download_speed_survives_overlapping_tos_and_same_percent(self):
        from app.pipeline import download

        async def command(folder, *args, line):
            self.assertIn("%(progress.speed)s", args[args.index("--progress-template") + 1])
            line('DL none downloading "video.f140.m4a" NA NA')
            self.assertFalse(self.job["transfers"])
            self.audio_event(folder, line)
            with self.meter.stage("transcribe") as upload:
                upload(0.10, transfer={"bps": 512, "percent": 50})
                for speed in (1000, 2000):
                    line(f'DL avc1 downloading "video.f137.mp4" 30.0 {speed}')
                    self.assertEqual(self.job["transfers"]["download"]["bps"], speed)
                    self.assertEqual(self.job["transfers"]["transcribe"]["percent"], 50)
                upload(0.20)
                self.assertEqual(set(self.job["transfers"]), {"download"})
                line('DL avc1 finished "video.f137.mp4" 100.0 1000')
                self.assertFalse(self.job["transfers"])
            (folder / "video.mkv").touch()

        with patch("app.pipeline.run", side_effect=command), self.meter.stage("download") as step:
            await download(self.folder, self.job, self.job.update, step, asyncio.Future())
        self.assertFalse(self.job["transfers"])

    async def test_starts_before_download_finishes(self):
        running = asyncio.Event()
        self.job["language"] = "ja"

        async def extract(folder, source, meter):
            self.assertEqual(source.read_bytes(), b"track")
            return folder / "speech.wav", 120

        async def command(folder, *args, line):
            if "yt_dlp" in args:
                self.assertTrue(args[args.index("-f") + 1].startswith("ba["))
                self.audio_event(folder, line)
                await running.wait()
                (folder / "video.mkv").touch()
            else:
                self.assertEqual(args[0], "whisper-cli")
                self.assertEqual(set(self.job["active"]), {"download", "transcribe"})
                running.set()
                (folder / "whisper.srt").write_text(srt([Cue(0, 1000, "朝")], "ja"))

        with (
            patch("app.pipeline.run", side_effect=command),
            patch("app.pipeline.extract", side_effect=extract),
            patch("app.pipeline.translate", side_effect=AssertionError),
        ):
            _, cues = await self.prepare()
        self.assertEqual(cues[0].ja, "朝")
        self.assertEqual(self.job["active"], {})
        self.assertFalse((self.folder / "early-audio").exists())
        self.assertTrue((self.folder / "source.mkv").exists())

    async def test_muxed_only_uses_complete_source(self):
        self.job["language"] = "ja"

        async def command(folder, *args, line):
            line('DL avc1 finished "video.mp4" 100.0%')
            (folder / "video.mkv").touch()

        with (
            patch("app.pipeline.run", side_effect=command),
            patch(
                "app.pipeline.extract", return_value=(self.folder / "speech.wav", 120)
            ) as extract,
            patch("app.pipeline.recognize", return_value=[Cue(1, 200, "朝")]),
        ):
            await self.prepare()
        self.assertEqual(extract.await_args.args[1], self.folder / "source.mkv")

    async def test_cancel_reaps_both_sides(self):
        entered = asyncio.Event()
        exited = []

        async def command(folder, *args, line):
            if "yt_dlp" in args:
                self.audio_event(folder, line)
            else:
                entered.set()
            try:
                await asyncio.Event().wait()
            finally:
                exited.append(args[0])

        with (
            patch("app.pipeline.run", side_effect=command),
            patch("app.pipeline.extract", return_value=(self.folder / "speech.wav", 120)),
        ):
            task = asyncio.create_task(self.prepare())
            await asyncio.wait_for(entered.wait(), 2)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertEqual(len(exited), 2)
        self.assertFalse((self.folder / "early-audio").exists())
        self.assertFalse((self.folder / "lines.json").exists())

    async def test_download_failure_stops_recognition(self):
        started = asyncio.Event()
        stopped = asyncio.Event()

        async def command(folder, *args, line):
            if "yt_dlp" in args:
                self.audio_event(folder, line)
                await started.wait()
                raise CommandError("download failed")
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                stopped.set()

        with (
            patch("app.pipeline.run", side_effect=command),
            patch("app.pipeline.extract", return_value=(self.folder / "speech.wav", 120)),
        ):
            with self.assertRaisesRegex(CommandError, "download failed"):
                await self.prepare()
        self.assertTrue(stopped.is_set())

    async def stream(self, change=False, fail=False):
        (self.folder / "source.mkv").touch()
        translated = asyncio.Event()
        calls = []

        async def api(_, lines):
            calls.append(list(lines))
            translated.set()
            if fail:
                raise RuntimeError("API error")
            return {key: "译" + v for key, v in lines.items()}

        async def whisper(folder, *args, line):
            final = []
            for i in range(2 * BATCH_SIZE + 2):
                cue = Cue(i * 1000, i * 1000 + 800, f"第{i}句")
                final.append(cue)
                line(f"[{stamp(cue.start)} --> {stamp(cue.end)}]  {cue.ja}".replace(",", "."))
                if i == BATCH_SIZE - 1:
                    await translated.wait()  # cannot succeed with serial translation
            if change:
                final[0].ja = "正式字幕"
            (folder / "whisper.srt").write_text(srt(final, "ja"))

        with (
            patch("app.pipeline.run", side_effect=whisper),
            patch("app.pipeline.extract", return_value=(self.folder / "speech.wav", 120)),
            patch("app.translate.batch", side_effect=api),
        ):
            _, cues = await self.prepare()
        self.assertTrue(all(c.zh == "译" + c.ja for c in cues))
        return calls

    async def test_early_batches_reused_in_order(self):
        calls = await self.stream()
        self.assertEqual(len(calls), 3)
        self.assertEqual(
            [int(k) for group in calls for k in group], list(range(1, 2 * BATCH_SIZE + 3))
        )

    async def test_changed_final_text_invalidates_one_batch(self):
        calls = await self.stream(change=True)
        self.assertEqual(len(calls), 4)
        self.assertEqual(calls[0], calls[2])
        self.assertEqual(
            json.loads((self.folder / "lines.json").read_text())[0]["zh"], "译正式字幕"
        )

    async def test_translation_failure_preserves_transcript(self):
        with self.assertRaisesRegex(RuntimeError, "API error"):
            await self.stream(fail=True)
        self.assertTrue((self.folder / "recognition.srt").exists())
        self.assertTrue((self.folder / "audio.srt").exists())
        self.assertFalse((self.folder / "lines.json").exists())

        async def api(_, lines):
            return dict.fromkeys(lines, "中文")

        with (
            patch("app.pipeline.run", side_effect=AssertionError),
            patch("app.translate.batch", side_effect=api),
        ):
            await self.prepare()

    async def test_incomplete_token_retries_before_translation(self):
        (self.folder / "source.mkv").touch()
        attempts = []

        async def whisper(folder, *args, line):
            attempts.append(args)
            if len(attempts) == 1:
                line("[00:00:00.000 --> 00:00:01.000]  こ\ufffd")
            (folder / "whisper.srt").write_text(srt([Cue(0, 1000, "こんにちは")], "ja"))

        with (
            patch("app.pipeline.run", side_effect=whisper),
            patch("app.pipeline.extract", return_value=(self.folder / "speech.wav", 120)),
            patch("app.translate.batch", return_value={"1": "你好"}) as api,
        ):
            _, cues = await self.prepare()
        self.assertEqual(api.await_args.args[1], {"1": "こんにちは"})
        self.assertEqual(api.await_count, 1)
        self.assertEqual(cues[0].zh, "你好")
        self.assertIn("-nf", attempts[0])
        self.assertIn("-mc", attempts[1])
        self.assertNotIn("-nf", attempts[1])

    async def test_unreadable_early_track_falls_back_to_merged_source(self):
        self.job["language"] = "ja"

        async def command(folder, *args, line):
            self.audio_event(folder, line)
            (folder / "video.mkv").touch()

        with (
            patch("app.pipeline.run", side_effect=command),
            patch(
                "app.pipeline.extract",
                side_effect=[CommandError("decode"), (self.folder / "speech.wav", 120)],
            ) as extract,
            patch("app.pipeline.recognize", return_value=[Cue(0, 1000, "朝")]),
        ):
            await self.prepare()
        self.assertEqual(extract.await_count, 2)
        self.assertEqual(extract.await_args.args[1], self.folder / "source.mkv")

    async def test_reused_files_are_independent_of_edits_and_deletion(self):
        queue = Queue(self.folder)
        spec = JobSpec(url=self.job["url"])
        first = queue.create(spec)
        folder = self.folder / first["id"]
        (folder / "source.mkv").write_bytes(b"clip")
        (folder / "poster.jpg").touch()
        (folder / "recognition.srt").write_text(srt([Cue(0, 500, "朝")], "ja"))
        with patch("app.translate.batch", return_value={"1": "早上"}):
            await prepare(folder, first, Progress(first, first.update))
        (folder / "lines.json").write_text("manual changes")
        queue.persist(first, status="done")
        second = queue.create(JobSpec(url=spec.url, reuse_from=first["id"]))
        reuse = self.folder / second["id"]
        self.assertFalse((reuse / "lines.json").exists())
        shutil.rmtree(folder)
        with (
            patch("app.pipeline.download", side_effect=AssertionError),
            patch("app.pipeline.recognize", side_effect=AssertionError),
            patch("app.translate.batch", side_effect=AssertionError),
        ):
            _, cues = await prepare(reuse, second, Progress(second, second.update))
        self.assertEqual(cues, [Cue(0, 500, "朝", "早上")])
        self.assertEqual((reuse / "source.mkv").read_bytes(), b"clip")

    async def test_reuse_requires_matching_url_and_model_for_transcript(self):
        queue = Queue(self.folder)
        first = queue.create(JobSpec(url=self.job["url"]))
        folder = self.folder / first["id"]
        (folder / "source.mkv").touch()
        (folder / "recognition.srt").touch()
        (folder / "zh-1.json").touch()
        queue.persist(first, status="done")
        changed = queue.create(JobSpec(url=first["url"], model="turbo", reuse_from=first["id"]))
        other = self.folder / changed["id"]
        self.assertTrue((other / "source.mkv").exists())
        self.assertFalse((other / "recognition.srt").exists())
        self.assertFalse((other / "zh-1.json").exists())
        fresh = queue.create(JobSpec(url=first["url"]))
        self.assertFalse((self.folder / fresh["id"] / "source.mkv").exists())
        with self.assertRaises(HTTPException):
            queue.create(JobSpec(url="https://youtu.be/otherclip12", reuse_from=first["id"]))

    async def test_profiles_and_video_copy(self):
        for profile, position, expected in (
            ("fast", "band", "ultrafast"),
            ("hardware", "top", "h264_videotoolbox"),
            ("quality", "bottom", "superfast"),
            ("quality", "soft", "copy"),
        ):
            self.job.update(encoding=profile, position=position)
            self.info["sub"] = position == "soft"
            (self.folder / "building.mp4").touch()
            with patch("app.pipeline.run") as command:
                await encode(self.folder, self.job, self.info, 0, self.job.update, lambda _: None)
            args = command.await_args.args
            self.assertIn(expected, args)
            self.assertEqual(args[args.index("-c:a") + 1], "copy")
            if position == "soft":
                self.assertEqual(args[args.index("-c:v") + 1], "copy")
                self.assertNotIn("-vf", args)
