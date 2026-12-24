import asyncio
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx
from pydantic import ValidationError

from app import pipeline, writing
from app.bilibili import Draft
from app.config import JobSpec
from app.main import Queue, app

SOURCE = {"title": "原題", "description": "原文の一行目\nhttps://example.org/"}
SUGGESTIONS = {"titles": ["标题一", "标题二", "标题三"], "tags": ["日语", "学习", "生活"]}
TRANSLATION = {"translation": "原文的第一行\nhttps://example.org/"}


class WritingTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch("app.bilibili.Credentials.load", return_value=None))
        self.queue = Queue(self.root)
        self.enterContext(patch.object(app.state, "queue", self.queue, create=True))
        self.job = self.queue.create(JobSpec(url="https://youtu.be/abcdefghijk"))
        self.folder = self.root / self.job["id"]
        self.url = "/api/jobs/" + self.job["id"] + "/bilibili"
        self.api = await self.enterAsyncContext(
            httpx.AsyncClient(
                base_url="http://127.0.0.1:8765",
                transport=httpx.ASGITransport(app=app),
                headers={"X-Jimaku": "1"},
            )
        )
        self.key = self.enterContext(patch("app.config.key", return_value="fake-key"))
        self.extract = self.enterContext(
            patch("app.pipeline.run", return_value="SOURCE " + json.dumps(SOURCE))
        )
        self.requests = []
        self.result = SUGGESTIONS
        self.enterContext(
            patch(
                "app.translate.translation_client",
                side_effect=lambda: httpx.AsyncClient(transport=httpx.MockTransport(self.handle)),
            )
        )

    def handle(self, request):
        self.requests.append(request)
        return httpx.Response(
            200, json={"choices": [{"message": {"content": json.dumps(self.result)}}]}
        )

    async def test_metadata_backfill_refresh_and_reuse(self):
        self.assertIsNone((await self.api.get(self.url)).json()["source"])
        self.extract.assert_not_awaited()
        for _ in range(2):
            result = await self.api.post(self.url + "/source")
            self.assertEqual(result.json(), SOURCE)
        self.extract.assert_awaited_once()
        args = self.extract.await_args.args
        self.assertIn("--skip-download", args)
        self.assertIn("--ignore-config", args)
        self.assertEqual(args[-1], self.job["url"])
        self.assertNotIn(SOURCE["description"], str((await self.api.get("/api/jobs")).json()))
        (self.folder / "source.mkv").touch()
        self.queue.persist(self.job, status="done")
        new = self.queue.create(JobSpec(url=self.job["url"], reuse_from=self.job["id"]))
        self.extract.return_value = 'SOURCE {"title":"新标题","description":null}'
        refreshed = await self.api.post(self.url + "/source?refresh=true")
        self.assertEqual(refreshed.json(), {"title": "新标题", "description": ""})
        self.assertEqual(pipeline.cached_source(self.root / new["id"]), SOURCE)
        empty = await self.api.post(self.url + "/deepseek/translate")
        self.assertEqual(empty.status_code, 422)
        self.assertFalse(self.requests)

    async def test_opt_in_generation_preserves_draft_and_sends_only_original_material(self):
        await self.api.post("/api/bilibili/template", json={"text": "私有模板"})
        saved = await self.api.post(
            self.url + "/draft",
            json={"title": "手写标题", "desc": "手写正文", "desc_prefix": "旧模板", "tag": "手写"},
        )
        self.assertFalse(self.requests)
        suggestions = await self.api.post(self.url + "/deepseek/suggest")
        self.assertEqual(suggestions.json(), {"source": SOURCE, **SUGGESTIONS})
        self.result = TRANSLATION
        translated = await self.api.post(self.url + "/deepseek/translate")
        self.assertEqual(translated.json(), {"source": SOURCE, **TRANSLATION})
        self.assertEqual(self.job["bilibili"], saved.json())
        self.extract.assert_awaited_once()
        self.assertEqual(len(self.requests), 2)
        for req, expected in zip(
            self.requests, [SOURCE, {"description": SOURCE["description"]}], strict=True
        ):
            self.assertEqual(str(req.url), "https://api.deepseek.com/chat/completions")
            self.assertEqual(req.headers["Authorization"], "Bearer fake-key")
            self.assertEqual(
                json.loads(json.loads(req.content)["messages"][1]["content"]), expected
            )
        info = (await self.api.get(self.url)).json()
        self.assertFalse(info["configured"])
        self.assertEqual(info["writing"], {**SUGGESTIONS, **TRANSLATION})
        self.assertNotIn("fake-key", str(info))
        self.assertEqual(len(self.requests), 2)
        self.extract.return_value = 'SOURCE {"title":"別の題","description":"別の説明"}'
        await self.api.post(self.url + "/source?refresh=true")
        self.assertEqual((await self.api.get(self.url)).json()["writing"], {})

    async def test_template_reusable_clearable_and_frozen_in_saved_draft(self):
        endpoint = "/api/bilibili/template"
        template = "固定内容\n第二行"
        await self.api.post(endpoint, json={"text": template})
        await self.api.post(self.url + "/draft", json={"desc_prefix": template, "desc": "手写正文"})
        other = self.queue.create(JobSpec(url=self.job["url"]))
        info = (await self.api.get("/api/jobs/" + other["id"] + "/bilibili")).json()
        self.assertEqual(info["template"], template)
        await self.api.post(endpoint, json={"text": ""})
        self.assertEqual(writing.load_template(self.root), "")
        restored = Queue(self.root)
        restored.restore()
        draft = Draft(**restored.get(self.job["id"])["bilibili"]["draft"])
        self.assertEqual(draft.description, template + "\n\n手写正文")
        self.assertEqual(
            (await self.api.post(endpoint, json={"text": "字" * 250})).status_code, 422
        )
        self.assertFalse(self.requests)

    def test_prefix_count_includes_separator_and_payload_omits_local_fields(self):
        draft = Draft(title="稿件", tag="标签", tid=1, desc_prefix="序", desc="文" * 246)
        data = draft.payload(self.job)
        self.assertEqual(data["desc"], "序\n\n" + "文" * 246)
        self.assertNotIn("desc_prefix", data)
        self.assertEqual(Draft(desc="旧稿").description, "旧稿")
        self.assertEqual(Draft(desc_prefix="模板").description, "模板")
        with self.assertRaises(ValidationError):
            Draft(desc_prefix="序", desc="文" * 247)

    async def test_missing_key_unavailable_source_invalid_model_and_locked_job(self):
        self.key.return_value = ""
        self.assertEqual((await self.api.post(self.url + "/deepseek/suggest")).status_code, 409)
        self.extract.assert_not_awaited()
        self.key.return_value = "fake-key"
        self.extract.side_effect = pipeline.CommandError("hidden-raw-error")
        failure = await self.api.post(self.url + "/deepseek/translate")
        self.assertEqual(failure.status_code, 502)
        self.assertNotIn("hidden-raw-error", failure.text)
        self.assertFalse(self.requests)
        self.queue.persist(self.job, title="标题")
        result = await self.api.post(self.url + "/deepseek/suggest")
        self.assertEqual(result.json()["titles"], SUGGESTIONS["titles"])
        self.assertIsNone(result.json()["source"])
        self.assertEqual((await self.api.get(self.url)).json()["writing"], SUGGESTIONS)
        self.result = {"titles": ["标题", "标题", "字" * 80], "tags": ["一", "二"]}
        self.assertEqual((await self.api.post(self.url + "/deepseek/suggest")).status_code, 502)
        self.queue.persist(self.job, bilibili={"state": "armed"})
        self.assertEqual((await self.api.post(self.url + "/deepseek/suggest")).status_code, 409)
        self.assertEqual(len(self.requests), 2)

    async def test_new_download_caches_full_source_without_another_request(self):
        async def command(folder, *args, line):
            self.assertIn("before_dl:" + pipeline.SOURCE_PRINT, args)
            line("SOURCE " + json.dumps(SOURCE))
            (folder / "video.mkv").touch()

        self.extract.side_effect = command
        with patch("app.pipeline.probe", return_value={}):
            await pipeline.download(
                self.folder, self.job, self.job.update, lambda _: None, asyncio.Future()
            )
        self.assertEqual(self.job["title"], SOURCE["title"])
        self.assertEqual((await self.api.post(self.url + "/source")).json(), SOURCE)
        self.extract.assert_awaited_once()
        self.assertFalse(self.requests)
