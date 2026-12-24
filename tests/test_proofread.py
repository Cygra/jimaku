import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx

from app import pipeline, proofread
from app.config import JobSpec
from app.main import Queue, app

ORIGINAL = {"ja": "桜田ファミリア", "zh": "樱田家族"}
SUGGESTION = {"ja": "サグラダファミリア", "zh": "圣家堂", "reason": "根据标题统一名称"}


class ProofreadTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch("app.bilibili.Credentials.load", return_value=None))
        self.q = Queue(root)
        self.enterContext(patch.object(app.state, "queue", self.q, create=True))
        self.job = self.q.create(JobSpec(url="https://youtu.be/abcdefghijk"))
        self.folder = root / self.job["id"]
        self.q.persist(self.job, status="done", title="制作模型")
        self.saved = [
            {"start": 1000 * i, "end": 1000 * (i + 1), "ja": f"字幕{i}", "zh": f"译文{i}"}
            for i in range(10)
        ]
        (self.folder / "lines.json").write_text(json.dumps(self.saved))
        self.source = self.folder / pipeline.SOURCE_FILE
        self.source.write_text(json.dumps({"title": "制作模型", "description": "原片简介"}))
        self.api = await self.enterAsyncContext(
            httpx.AsyncClient(
                base_url="http://127.0.0.1:8765",
                transport=httpx.ASGITransport(app=app),
                headers={"X-Jimaku": "1"},
            )
        )
        self.url = "/api/jobs/" + self.job["id"] + "/proofread"
        self.completion = self.enterContext(
            patch("app.translate.json_completion", return_value={"5": SUGGESTION})
        )
        self.enterContext(
            patch(
                "app.translate.translation_client",
                side_effect=lambda: httpx.AsyncClient(trust_env=False),
            )
        )

    async def post(self, edits=None, start=4):
        return await self.api.post(self.url, json={"start": start, "lines": edits or [ORIGINAL]})

    async def test_preview_uses_editor_text_and_context_and_preserves_saved_subtitles(self):
        for _ in range(2):
            res = await self.post()
            self.assertEqual(res.status_code, 200, res.text)
            self.assertEqual(res.json(), {"changes": {"5": SUGGESTION}, "description": True})
        self.completion.assert_awaited_once()
        payload = self.completion.await_args.args[2]
        self.assertEqual(payload["lines"], {"5": ORIGINAL})
        self.assertEqual(payload["description"], "原片简介")
        self.assertEqual([x["zh"] for x in payload["before"]], ["译文1", "译文2", "译文3"])
        self.assertEqual([x["ja"] for x in payload["after"]], ["字幕5", "字幕6", "字幕7"])
        self.assertEqual(json.loads((self.folder / "lines.json").read_text()), self.saved)
        self.assertEqual(self.job["status"], "done")
        self.assertNotIn("bilibili", self.job)
        await self.post([{**ORIGINAL, "zh": "已修改"}])
        self.source.unlink()
        res = await self.post()
        self.assertFalse(res.json()["description"])
        self.assertEqual(self.completion.await_args.args[2]["title"], "制作模型")
        self.assertEqual(self.completion.await_count, 3)

    async def test_rejects_extra_ids_and_does_not_cache_errors(self):
        self.completion.return_value = {"6": SUGGESTION}
        self.assertEqual((await self.post()).status_code, 502)
        self.completion.return_value = {}
        self.assertEqual((await self.post()).json()["changes"], {})
        self.assertEqual(self.completion.await_count, 2)

    async def test_deleted_and_running_lines_and_size_limit(self):
        self.assertEqual((await self.post([{"ja": "", "zh": ""}])).json()["changes"], {})
        self.assertEqual((await self.post(start=10)).status_code, 422)
        self.assertEqual((await self.post([ORIGINAL] * 49)).status_code, 422)
        self.q.persist(self.job, status="running")
        self.assertEqual((await self.post()).status_code, 409)
        self.completion.assert_not_awaited()

    async def test_japanese_only_does_not_add_translations(self):
        self.q.persist(self.job, language="ja")
        self.completion.return_value = {"5": {"ja": "サグラダファミリア", "reason": "标题"}}
        result = await self.post()
        self.assertNotIn("zh", result.json()["changes"]["5"])
        self.assertNotIn("zh", self.completion.await_args.args[2]["lines"]["5"])

    async def test_reject_stale_preview(self):
        async def restart(*args, **kwargs):
            self.q.enqueue(self.job)
            return {"5": SUGGESTION}

        self.completion.side_effect = restart
        self.assertEqual((await self.post()).status_code, 409)

    def test_validates_changed_fields(self):
        self.assertEqual(
            proofread.checked({"1": {**ORIGINAL, "reason": "no change"}}, {"1": ORIGINAL}), {}
        )
        for invalid in (
            [],
            {"1": {}},
            {"1": {"start": 0, **SUGGESTION}},
            {"1": {"zh": "", "reason": "空"}},
            {"1": {"zh": "文" * 1001, "reason": "长"}},
            {"1": {"zh": None, "reason": "非法"}},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                proofread.checked(invalid, {"1": ORIGINAL})
