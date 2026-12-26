import asyncio
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx
from pydantic import ValidationError
from yt_dlp import YoutubeDL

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

    def setup_seasons(self):
        self.cli = self.queue.publisher.biliup
        self.cli.account = {"uid": 37, "nickname": "账号隐私"}
        self.recommend = self.url + "/deepseek/seasons?uid=37"
        ep = {
            "seasonId": 15,
            "sectionId": 101,
            "archiveState": 0,
            "state": 0,
            "title": "试驾 CB400",
        }
        self.catalog = [
            {
                "season": {"id": 15, "title": "机车", "mid": 37, "captcha_token": "隐私"},
                "sections": {
                    "sections": [{"id": 101, "title": "试驾"}, {"id": 102, "title": "花絮"}]
                },
                "part_episodes": [
                    {**ep, "bvid": "隐私"},
                    {**ep, "seasonId": 999, "title": "其他合集"},
                    {**ep, "archiveState": -1, "title": "未通过审核"},
                    {**ep, "sectionId": 103, "title": "其他小节"},
                ],
            },
            {
                "season": {"id": 16, "title": "旅行", "mid": 37},
                "sections": {"sections": [{"id": 201, "title": "正片"}]},
            },
            {"season": {"id": 17, "title": "无小节"}, "sections": {"sections": []}},
        ]
        self.command = self.enterContext(
            patch.object(self.cli.runtime, "command", return_value=self.catalog)
        )
        self.result = {"matches": [{"number": 2, "reason": "试驾拍摄幕后"}]}

    async def test_recommendation_uses_numbered_choices_not_draft_or_credentials(self):
        self.setup_seasons()
        metadata = {**SOURCE, "channel": "频道", "categories": ["汽车"], "tags": ["机车"]}
        self.extract.return_value = "SOURCE " + json.dumps({**metadata, "private": "隐私"})
        saved = await self.api.post(
            self.url + "/draft", json={"title": "手写标题", "desc_prefix": "模板", "tag": "自选"}
        )
        await self.api.get(self.url)
        self.command.assert_not_awaited()
        self.assertFalse(self.requests)
        response = await self.api.post(self.recommend)
        self.assertEqual(response.status_code, 200)
        self.command.assert_awaited_once_with("season", "list")
        target = {
            "uid": 37,
            "season_id": 15,
            "section_id": 102,
            "title": "机车",
            "section_title": "花絮",
        }
        self.assertEqual(response.json()["matches"], [{"target": target, "reason": "试驾拍摄幕后"}])
        self.assertEqual(self.job["bilibili"], saved.json())
        sent = json.loads(json.loads(self.requests[0].content)["messages"][1]["content"])
        self.assertEqual(
            sent,
            {
                "video": metadata,
                "candidates": [
                    {"number": 1, "season": "机车", "section": "试驾", "examples": ["试驾 CB400"]},
                    {"number": 2, "season": "机车", "section": "花絮", "examples": []},
                    {"number": 3, "season": "旅行", "section": "正片", "examples": []},
                ],
            },
        )
        self.result = SUGGESTIONS
        await self.api.post(self.url + "/deepseek/suggest")
        sent = json.loads(json.loads(self.requests[1].content)["messages"][1]["content"])
        self.assertEqual(sent, SOURCE)
        self.assertEqual((await self.api.get(self.url)).json()["writing"], SUGGESTIONS)
        self.assertTrue((await self.api.post(self.recommend)).json()["cached"])
        self.assertEqual(len(self.requests), 2)

    async def test_season_cache_tracks_catalog_source_and_explicit_refresh(self):
        self.setup_seasons()
        self.result = {"matches": [], "reason": "没有相符的主题"}
        for expected in (False, True):
            response = (await self.api.post(self.recommend)).json()
            self.assertEqual(response["matches"], [])
            self.assertEqual(response["cached"], expected)
            self.assertEqual(response["reason"], "没有相符的主题")
        self.assertEqual(len(self.requests), 1)
        self.catalog[0]["season"]["title"] = "摩托"
        self.assertFalse((await self.api.post(self.recommend)).json()["cached"])
        self.catalog[0]["part_episodes"][0]["title"] = "试驾另一款"
        self.assertFalse((await self.api.post(self.recommend)).json()["cached"])
        self.extract.return_value = "SOURCE " + json.dumps({**SOURCE, "uploader": "新频道"})
        await self.api.post(self.url + "/source?refresh=true")
        self.assertFalse((await self.api.post(self.recommend)).json()["cached"])
        self.assertFalse((await self.api.post(self.recommend + "&refresh=true")).json()["cached"])
        self.assertEqual(len(self.requests), 5)

    async def test_invalid_season_answers_are_not_cached(self):
        self.setup_seasons()
        for numbers in ((4,), (0,), (-1,), ("2",), (True,), (1, 1), (1, 2), ()):
            self.result = {"matches": [{"number": n, "reason": "测试"} for n in numbers]}
            self.assertEqual((await self.api.post(self.recommend)).status_code, 502)
        self.result = {"matches": [{"number": 3, "reason": "  "}]}
        self.assertEqual((await self.api.post(self.recommend)).status_code, 502)
        self.assertFalse((self.folder / "season-suggestion.json").exists())

    async def test_recommendation_rejects_unknown_account_locked_jobs_and_empty_catalog(self):
        self.setup_seasons()
        self.key.return_value = ""
        self.assertEqual((await self.api.post(self.recommend)).status_code, 409)
        self.key.return_value = "fake-key"
        self.assertEqual((await self.api.post(self.recommend + "9")).status_code, 409)
        self.command.assert_not_awaited()
        self.command.return_value = [self.catalog[-1]]
        self.assertEqual((await self.api.post(self.recommend)).status_code, 409)
        self.queue.persist(self.job, bilibili={"state": "submitted"})
        self.assertEqual((await self.api.post(self.recommend)).status_code, 409)
        self.extract.assert_not_awaited()
        self.assertFalse(self.requests)

    async def test_recommendation_title_fallback_and_account_switch(self):
        self.setup_seasons()
        self.extract.side_effect = pipeline.CommandError("隐私")
        self.queue.persist(self.job, title="试驾片场花絮")
        response = (await self.api.post(self.recommend)).json()
        self.assertTrue(response["title_only"])
        self.assertNotIn("隐私", self.requests[0].content.decode())

        async def switch(*args, **kwargs):
            self.assertFalse(self.cli.lock.locked())
            self.cli.account = {"uid": 99}
            return {"matches": [{"number": 3, "reason": "新建议"}]}

        with patch("app.translate.json_completion", side_effect=switch):
            result = await self.api.post(self.recommend + "&refresh=true")
        self.assertEqual(result.status_code, 409)
        self.assertNotIn("新建议", (self.folder / "season-suggestion.json").read_text())

    def test_source_template_extracts_only_selected_video_fields(self):
        info = {**SOURCE, "channel": "频道", "tags": ["映像"], "categories": ["Film"]}
        with YoutubeDL({"quiet": True}) as ydl:
            text = ydl.evaluate_outtmpl(pipeline.SOURCE_PRINT, {**info, "private": "隐私"})
        self.assertNotIn("private", text)
        self.assertEqual(pipeline.parse_source(text.removeprefix("SOURCE ")), info)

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
            await asyncio.sleep(0)
            poster.assert_awaited_once_with(self.folder, self.job["url"])
            (folder / "video.mkv").touch()

        self.extract.side_effect = command
        with (
            patch("app.pipeline.probe", return_value={}),
            patch("app.pipeline.covers.fetch_poster") as poster,
        ):
            await pipeline.download(
                self.folder, self.job, self.job.update, lambda _: None, asyncio.Future()
            )
        self.assertEqual(self.job["title"], SOURCE["title"])
        self.assertEqual((await self.api.post(self.url + "/source")).json(), SOURCE)
        self.extract.assert_awaited_once()
        self.assertFalse(self.requests)
