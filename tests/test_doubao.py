import asyncio
import gzip
import json
import struct
import threading
import unittest
import wave
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import tos

from app import config, doubao, main, recording
from app.pipeline import prepare
from app.progress import Progress
from app.subtitles import Cue, parse_srt

URL = "https://youtu.be/abcdefghijk"
CFG = {
    "TOS_BUCKET": "test-bucket",
    "TOS_REGION": "cn-beijing",
    "TOS_ACCESS_KEY_ID": "example-id",
    "TOS_SECRET_ACCESS_KEY": "example-secret",
}
RESULT = {
    "audio_info": {"duration": 1000},
    "result": {
        "utterances": [
            {"start_time": 10, "end_time": 510, "text": "お元気ですか？"},
            {"start_time": 500, "end_time": 1100, "text": " はい。 "},
        ]
    },
}
EXPECTED = [Cue(10, 510, "お元気ですか？"), Cue(510, 1000, "はい。")]


def reply(payload, last=False):
    data = gzip.compress(json.dumps(payload).encode())
    return bytes((0x11, 0x93 if last else 0x91, 0x11, 0)) + struct.pack(">iI", 1, len(data)) + data


class Tests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.audio = self.folder / "speech.wav"
        self.write_wav(1)
        self.key = self.enterContext(patch("app.config.doubao_key", return_value="private-key"))
        self.settings = self.enterContext(patch("app.config.tos_settings", return_value=CFG))
        self.progress = MagicMock()

    def write_wav(self, seconds):
        with wave.open(str(self.audio), "wb") as f:
            f.setparams((1, 2, 16000, 0, "NONE", ""))
            f.writeframes(b"\x11\x00" * (seconds * 16000))

    async def test_stream_protocol_and_cache(self):
        ws = AsyncMock()
        ws.recv.side_effect = [reply({}), reply({"result": {"text": "途中"}}), reply(RESULT, True)]
        with patch("app.doubao.websockets.connect") as connect:
            connect.return_value.__aenter__.return_value = ws
            for _ in range(2):
                cues = await doubao.transcribe(self.audio, self.progress, lambda _: None)
                self.assertEqual(cues, EXPECTED)
            connect.assert_called_once()
            headers = connect.call_args.kwargs["additional_headers"]
            self.assertEqual(headers["X-Api-Key"], "private-key")
            self.assertEqual(headers["X-Api-Resource-Id"], "volc.seedasr.sauc.duration")
        packets = [c.args[0] for c in ws.send.await_args_list]
        self.assertEqual(len(packets), 6)
        self.assertEqual(json.loads(gzip.decompress(packets[0][12:]))["audio"]["language"], "ja-JP")
        self.assertEqual(struct.unpack_from(">i", packets[-1], 4)[0], -6)
        self.assertEqual(packets[-1][1], 0x23)
        self.assertEqual(
            b"".join(gzip.decompress(p[12:]) for p in packets[1:]), b"\x11\x00" * 16000
        )

    async def test_stream_missing_tail_and_server_error(self):
        with self.assertRaisesRegex(doubao.DoubaoError, "完整"):
            doubao.final_rows(RESULT, 5000)
        with self.assertRaisesRegex(doubao.DoubaoError, "45000001") as e:
            doubao.response(b"\x11\xf0\x10\x00" + struct.pack(">I", 45000001) + b"private-key")
        self.assertNotIn("private-key", str(e.exception))
        with self.assertRaises(ValueError):
            doubao.response(reply(RESULT, True)[:-3])

    async def test_long_clip_no_lost_frames_retry_reuses_only_complete_parts(self):
        self.write_wav(128)
        with wave.open(str(self.audio)) as f:
            parts = list(doubao.parts(f))
        self.assertEqual(len(parts), 2)
        self.assertEqual(sum(len(p) for _, p in parts), 128 * 32000)
        self.assertEqual(parts[1][0] * 2, len(parts[0][1]))
        with patch(
            "app.doubao.recognize_part",
            side_effect=[[[100, 800, "朝"]], doubao.DoubaoError("断开"), [[0, 200, "夜"]]],
        ) as call:
            with self.assertRaises(doubao.DoubaoError):
                await doubao.transcribe(self.audio, self.progress, lambda _: None)
            cues = await doubao.transcribe(self.audio, self.progress, lambda _: None)
            self.assertEqual(call.await_count, 3)
            self.assertEqual(cues[-1].start, parts[1][0] // 16)

    async def test_missing_configuration_stops_before_download(self):
        self.assertEqual(config.JobSpec(url=URL).model, "doubao-tos")
        job = config.JobSpec(url=URL).model_dump()
        with patch("app.pipeline.download") as download:
            self.settings.return_value = dict.fromkeys(CFG, "")
            with self.assertRaisesRegex(doubao.DoubaoError, "TOS_BUCKET"):
                await prepare(self.folder, job, Progress(job, job.update))
            self.key.return_value = ""
            job["model"] = "doubao"
            with self.assertRaisesRegex(doubao.DoubaoError, "DOUBAO_API_KEY"):
                await prepare(self.folder, job, Progress(job, job.update))
            download.assert_not_called()

    async def test_private_upload_poll_result_and_exact_deletion(self):
        seen = []
        statuses = iter(["20000000", "20000002", "20000001", "20000000"])

        def api(req):
            seen.append(req)
            self.assertEqual(req.url.host, "openspeech.bytedance.com")
            self.assertEqual(req.headers["X-Api-Key"], "private-key")
            self.assertEqual(req.headers["X-Api-Resource-Id"], "volc.seedasr.auc")
            self.assertEqual(req.headers["X-Api-Request-Id"], seen[0].headers["X-Api-Request-Id"])
            if len(seen) == 1:
                payload = json.loads(req.content)
                self.assertEqual(payload["audio"]["language"], "ja-JP")
                self.assertTrue(payload["request"]["show_utterances"])
                self.assertTrue(
                    payload["audio"]["url"].startswith(
                        "https://test-bucket.tos-cn-beijing.volces.com/jimaku/tmp-audio/"
                    )
                )
                self.assertIn("X-Tos-Signature=", payload["audio"]["url"])
                self.assertEqual(req.headers["X-Api-Sequence"], "-1")
            else:
                self.assertEqual(json.loads(req.content), {})
            return httpx.Response(200, headers={"X-Api-Status-Code": next(statuses)}, json=RESULT)

        client = httpx.AsyncClient(transport=httpx.MockTransport(api))
        with (
            patch.object(tos.TosClientV2, "put_object_from_file") as put,
            patch.object(tos.TosClientV2, "delete_object") as delete,
            patch("app.recording.httpx.AsyncClient", return_value=client),
            patch("app.recording.asyncio.sleep", new_callable=AsyncMock),
        ):
            put.return_value.version_id = "single-upload"
            cues = await recording.transcribe(self.audio, 1, self.progress)
        self.assertEqual(cues, EXPECTED)
        self.assertEqual(
            [r.url.path.split("/")[-1] for r in seen], ["submit", "query", "query", "query"]
        )
        bucket, key, source = put.call_args.args
        self.assertEqual(source, str(self.audio))
        self.assertRegex(key, r"^jimaku/tmp-audio/[0-9a-f]{32}\.wav$")
        delete.assert_called_once_with(bucket, key, version_id="single-upload")
        self.assertFalse((self.folder / recording.PENDING).exists())
        self.assertEqual(parse_srt((self.folder / "recognition.srt").read_text(), 1), cues)
        self.assertEqual({p.name for p in self.folder.iterdir()}, {"speech.wav", "recognition.srt"})

    async def test_no_secret_echo_and_cleanup_on_asr_failure(self):
        with (
            patch("app.recording.upload", return_value="signed-url"),
            patch(
                "app.recording.recognize", side_effect=httpx.ConnectError("private-key signed-url")
            ),
            patch("app.recording.delete") as delete,
            self.assertRaises(doubao.DoubaoError) as failure,
        ):
            await recording.transcribe(self.audio, 1, self.progress)
        self.assertNotIn("private-key", str(failure.exception))
        self.assertNotIn("signed-url", str(failure.exception))
        delete.assert_called_once()
        self.assertFalse((self.folder / recording.PENDING).exists())

    async def test_cancel_waits_for_upload_before_deleting(self):
        entered = asyncio.Event()
        ready = threading.Event()
        loop = asyncio.get_running_loop()
        order = []

        def upload(*args):
            loop.call_soon_threadsafe(entered.set)
            ready.wait(5)
            order.append("uploaded")

        with (
            patch("app.recording.upload", side_effect=upload),
            patch("app.recording.delete", side_effect=lambda *_: order.append("deleted")),
            patch("app.recording.recognize") as asr,
        ):
            task = asyncio.create_task(recording.transcribe(self.audio, 1, self.progress))
            await asyncio.wait_for(entered.wait(), 3)
            task.cancel()
            await asyncio.sleep(0)
            self.assertFalse(task.done())
            ready.set()
            with self.assertRaises(asyncio.CancelledError):
                await task
            asr.assert_not_called()
        self.assertEqual(order, ["uploaded", "deleted"])

    async def test_tos_rate_is_throttled_and_published_on_event_loop(self):
        main_thread = threading.get_ident()
        updates = []

        def progress(fraction, **kw):
            updates.append((threading.get_ident(), fraction, kw))

        def put(*args, data_transfer_listener, **kwargs):
            self.assertNotEqual(threading.get_ident(), main_thread)
            for sent in (100, 500, 950):
                data_transfer_listener(sent, 1000, 100, None)
            return MagicMock(version_id=None)

        with (
            patch("app.progress.time") as timer,
            patch.object(tos.TosClientV2, "put_object_from_file", side_effect=put),
            patch("app.recording.recognize", return_value=RESULT),
            patch("app.recording.delete"),
        ):
            timer.monotonic.side_effect = (0, 0.1, 1, 2)
            timer.time.return_value = 10
            await recording.transcribe(self.audio, 1, progress)
        self.assertTrue(all(item[0] == main_thread for item in updates))
        self.assertEqual([u[2]["transfer"]["bps"] for u in updates if u[2]], [500, 450])
        self.assertEqual([round(u[1], 2) for u in updates], [0.1, 0.19, 0.2, 0.95])

    async def test_failed_delete_durable_marker_and_recovery(self):
        with (
            patch("app.recording.upload", return_value="signed-url"),
            patch("app.recording.recognize", return_value=RESULT),
            patch("app.recording.delete", side_effect=OSError("no permission")) as delete,
            patch("app.recording.asyncio.sleep", new_callable=AsyncMock),
            self.assertRaisesRegex(doubao.DoubaoError, "删除未确认"),
        ):
            await recording.transcribe(self.audio, 1, self.progress)
        self.assertEqual(delete.call_count, 3)
        marker = self.folder / recording.PENDING
        self.assertTrue((self.folder / "recognition.srt").is_file())
        self.assertNotIn("signed-url", marker.read_text())
        self.assertNotIn("example-secret", marker.read_text())
        with patch("app.recording.delete") as delete:
            with self.assertRaises(doubao.DoubaoError):
                await recording.cleanup(self.folder, {**CFG, "TOS_BUCKET": "wrong"})
            await recording.cleanup(self.folder)
            delete.assert_called_once()
        self.assertFalse(marker.exists())

    async def test_switch_preserves_draft_and_does_not_enqueue_or_replace_edits(self):
        q = main.Queue(self.folder)
        job = q.create(config.JobSpec(url=URL, model="turbo"))
        q.cancel(job["id"])
        draft = {"state": "draft", "draft": {"title": "作品"}}
        q.persist(job, bilibili=draft)
        folder = self.folder / job["id"]
        (folder / "source.mkv").touch()
        endpoint = f"/api/jobs/{job['id']}/model"
        with (
            patch.object(main.app.state, "queue", q, create=True),
            patch("app.main.doubao_key", return_value="private-key"),
        ):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=main.app),
                base_url="http://127.0.0.1:8765",
                headers={"X-Jimaku": "1"},
            ) as api:
                status = await api.get("/api/status")
                for secret in ["private-key", *CFG.values()]:
                    self.assertNotIn(secret, status.text)
                self.assertTrue(status.json()["tos"])
                before = q.todo.qsize()
                new = (await api.post(endpoint, json={"model": "doubao-tos"})).json()
                self.assertEqual(new["model"], "doubao-tos")
                self.assertEqual(new["bilibili"], draft)
                self.assertEqual(new["status"], "cancelled")
                self.assertEqual(q.todo.qsize(), before)
                (folder / "recognition.srt").touch()
                self.assertEqual(
                    (await api.post(endpoint, json={"model": "small"})).status_code, 409
                )
                self.assertEqual((await api.post(endpoint, json={"model": "bad"})).status_code, 422)
