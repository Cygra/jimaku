"""Per-export, opt-in publication. The export's own status is never changed here."""

import asyncio
import json
import sys
import time
from contextlib import asynccontextmanager
from typing import Literal

import httpx
from fastapi import APIRouter, Body, HTTPException, Request, Response
from pydantic import PositiveInt

from . import config, covers, pipeline, recommend, seasons, storage, translate, writing
from .bilibili import BiliError, Client, Credentials, Draft, Rejected, plan
from .biliup_cli import Biliup

router = APIRouter()
router.include_router(seasons.router)
Provider = Literal["official", "biliup"]
BUSY = {"waiting", "checking", "uploading_cover", "uploading", "merging", "submitting"}
UNCERTAIN = "提交结果未知，请先在 B 站创作中心核对稿件，避免重复投稿。"


def state(job):
    return job.get("bilibili", {}).get("state")


def interrupted(job):
    previous = state(job)
    if job.get("bilibili", {}).get("deleting"):
        return {"deleting": False, "error": "删除中断，请先到创作中心核对稿件。"}
    if previous == "submitted" and job["bilibili"].get("season_state") == "adding":
        return {"season_state": "pending"}
    if previous == "armed":
        return {"state": "draft", "error": "自动投稿已取消。"}
    if previous == "submitting":
        return {"state": "unknown", "error": UNCERTAIN}
    if previous in BUSY:
        return {"state": "failed", "error": "上次上传中断，可重新投稿。"}
    return {}


def ensure_idle(job):
    if job.get("bilibili", {}).get("deleting"):
        raise HTTPException(409, "正在删除 B 站稿件，请等待结束。")
    if state(job) in BUSY or job.get("bilibili", {}).get("season_state") == "adding":
        raise HTTPException(409, "正在向 B 站投稿，请等待结束。")


class Publisher:
    def __init__(self, queue):
        self.queue = queue
        self.credentials = Credentials.load()
        self.biliup = Biliup(queue.root)
        self.tasks = set()
        self.slot = asyncio.Lock()

    def require_credentials(self):
        if not self.credentials:
            raise HTTPException(409, "尚未配置 B 站授权，可先保存本地草稿。")

    @asynccontextmanager
    async def client(self):
        self.require_credentials()
        async with httpx.AsyncClient(timeout=httpx.Timeout(180, connect=15)) as http:
            yield Client(http, self.credentials)

    def update(self, job, **changes):
        record = job["bilibili"]
        if changes.get("state") in ("failed", "unknown"):
            changes["failed_at"] = record["state"]
        step = changes.get("state") or changes.get("season_state")
        if "state" in changes and "transfer" in record:
            changes["transfer"] = None
        if step:
            event = {"step": step, "at": time.time()}
            if "line" in changes:
                event["line"] = changes["line"]
            changes["events"] = [*record.get("events", []), event][-32:]
        self.queue.persist(job, bilibili={**record, **changes})

    def start(self, job):
        self.update(job, state="waiting")
        task = asyncio.create_task(self.publish(job))
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    async def close(self):
        await self.biliup.cancel_login(self.biliup.session)
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)

    async def join_season(self, job):
        record = job["bilibili"]
        target = Draft(**record["draft"]).season
        if not target or target.uid != record["uid"]:
            raise BiliError("请核对投稿账号和目标合集。")
        vid = record.get("bvid") or f"av{record['aid']}"
        change = seasons.Add(action="add", uid=target.uid, section_id=target.section_id, vids=[vid])
        self.update(job, season_state="adding")
        try:
            await seasons.edit(self.biliup, target.season_id, change, target=target)
        except (Exception, asyncio.CancelledError):
            self.update(job, season_state="pending")
            raise
        self.update(job, season_state="joined")

    async def publish(self, job):
        try:
            async with self.slot:
                folder = self.queue.root / job["id"]
                video = folder / "final.mp4"
                self.update(job, state="checking", total=video.stat().st_size)
                record = job["bilibili"]
                draft = Draft(**record["draft"])
                payload = draft.payload(job)
                cover = await covers.resolve(folder, job["url"], draft.cover)

                def update(**changes):
                    self.update(job, **changes)

                if record.get("provider") == "biliup":
                    receipt = await self.biliup.run(
                        record["uid"], video, payload, cover, update, season=draft.season
                    )
                    if draft.season:
                        receipt["season_state"] = "pending"
                else:
                    async with self.client() as client:
                        resource = await client.publish(video, payload, cover, update)
                    receipt = {"resource_id": resource}
                update(state="submitted", **receipt)
                # Keep the queue slot until the optional association finishes.
                # A pending review can prevent season.add even after a successful submit.
                if receipt.get("season_state") == "pending":
                    try:
                        await self.join_season(job)
                    except BiliError:
                        pass
        except Rejected as exc:
            self.update(job, state="failed", error=str(exc))
        except (Exception, asyncio.CancelledError) as exc:
            if state(job) in {"submitting", "submitted"} or isinstance(exc, asyncio.CancelledError):
                self.update(job, **interrupted(job))
            else:
                error = (
                    str(exc)
                    if isinstance(exc, (BiliError, covers.CoverError))
                    else "投稿失败，请检查本机配置和文件。"
                )
                self.update(job, state="failed", error=error)
            if isinstance(exc, asyncio.CancelledError):
                raise


@router.get("/api/biliup")
async def account_status(request: Request):
    return request.app.state.queue.publisher.biliup.snapshot()


@router.get("/api/biliup/qr/{session}")
async def login_qr(request: Request, session: str):
    data = request.app.state.queue.publisher.biliup.qr(session)
    if not data:
        raise HTTPException(404, "二维码尚未生成或已过期。")
    return Response(data, media_type="image/png")


@router.post("/api/biliup/{action}")
async def account_action(
    request: Request,
    action: Literal["login", "check", "cancel", "logout"],
    session: str = "",
):
    cli = request.app.state.queue.publisher.biliup
    try:
        if action == "login":
            return cli.start_login()
        if action == "cancel":
            await cli.cancel_login(session)
        elif action == "logout":
            cli.logout()
        else:
            async with cli.using("check"):
                await cli.check()
        return cli.snapshot()
    except BiliError as exc:
        raise HTTPException(409, str(exc)) from None
    except OSError:
        raise HTTPException(500, "无法读写 biliup 本机目录。") from None


@router.get("/api/jobs/{jid}/bilibili")
async def inspect_export(request: Request, jid: str):
    """Offline even when configured. No implicit contact with Bilibili."""
    q = request.app.state.queue
    job = q.get(jid)
    folder = q.root / jid
    source = pipeline.cached_source(folder)
    result = {
        "configured": bool(q.publisher.credentials),
        "biliup": q.publisher.biliup.snapshot(),
        "finder": sys.platform == "darwin",
        "template": writing.load_template(q.root),
        "source": source,
        "writing": writing.cached(folder, source or {"title": job["title"], "description": ""}),
    }
    if job["status"] == "done" and not (folder / "final.mp4").is_file():
        result["error"] = "本地成片已清理，请重新导出后再上传。"
    elif job["status"] == "done":
        try:
            result["media"] = await plan(q.root / jid / "final.mp4")
        except BiliError as exc:
            result["error"] = str(exc)
            if result["biliup"]["installed"]:
                try:
                    result["personal_media"] = await plan(folder / "final.mp4", open_platform=False)
                except BiliError:
                    pass
    return result


@router.post("/api/bilibili/categories")
async def categories(request: Request, provider: Provider = "official", uid: int | None = None):
    publisher = request.app.state.queue.publisher
    try:
        if provider == "biliup":
            cli = publisher.biliup
            async with cli.using("categories"):
                return await cli.categories(uid)
        async with publisher.client() as client:
            return await client.categories()
    except BiliError as exc:
        raise HTTPException(502, str(exc)) from None


def editable(job):
    ensure_idle(job)
    if state(job) in {"armed", "submitted", "unknown"}:
        raise HTTPException(409, "该任务已安排投稿或已提交，请刷新查看状态。")


@router.post("/api/bilibili/template")
async def save_template(request: Request, template: writing.Template):
    root = request.app.state.queue.root
    translate.save(root / writing.TEMPLATE, template.text)
    return template


async def original(q, jid, *, refresh=False):
    job = q.get(jid)
    editable(job)
    try:
        return await pipeline.source_info(q.root / jid, job["url"], refresh=refresh)
    except (pipeline.CommandError, OSError, ValueError):
        raise HTTPException(502, "未能读取 YouTube 原简介，请稍后重试或手动填写。") from None


@router.post("/api/jobs/{jid}/bilibili/source")
async def source(request: Request, jid: str, refresh: bool = False):
    return await original(request.app.state.queue, jid, refresh=refresh)


def check_writing(q, jid):
    job = q.get(jid)
    editable(job)
    if not config.key():
        raise HTTPException(409, "请在项目 .env 中设置 DEEPSEEK_API_KEY 后重试。")


async def writing_source(q, jid, *, title_fallback):
    try:
        return await original(q, jid)
    except HTTPException as exc:
        title = q.get(jid)["title"]
        if exc.status_code != 502 or not title_fallback or not title:
            raise
        return {"title": title, "description": ""}


@router.post("/api/jobs/{jid}/bilibili/deepseek/seasons")
async def suggest_seasons(request: Request, jid: str, uid: PositiveInt, refresh: bool = False):
    q = request.app.state.queue
    check_writing(q, jid)
    folder = q.root / jid
    cli = q.publisher.biliup
    try:
        async with cli.using("seasons"):
            items = await seasons.catalog(cli, uid, examples=True)
        targets, options = recommend.candidates(uid, items)
        # Release the biliup lock before contacting YouTube or DeepSeek.
        info = await writing_source(q, jid, title_fallback=True)
        editable(q.get(jid))
        cli.require_uid(uid)
        ranking, key, cached = await recommend.rank(folder, info, targets, options, refresh)
        job = q.get(jid)
        editable(job)
        cli.require_uid(uid)
    except BiliError as exc:
        raise HTTPException(409, str(exc)) from None
    except translate.DeepSeekError as exc:
        raise HTTPException(502, str(exc)) from None
    current = pipeline.cached_source(folder) or {"title": job["title"], "description": ""}
    if current != info:
        raise HTTPException(409, "原视频信息已更新，请重新推荐。")
    if not cached:
        translate.save(
            folder / "season-suggestion.json",
            json.dumps({"key": key, "ranking": ranking.model_dump()}, ensure_ascii=False),
        )
    return {
        "matches": [{"target": targets[m.number - 1], "reason": m.reason} for m in ranking.matches],
        "reason": ranking.reason,
        "cached": cached,
        "title_only": not any(v for k, v in info.items() if k != "title"),
    }


@router.post("/api/jobs/{jid}/bilibili/deepseek/{action}")
async def write_copy(request: Request, jid: str, action: Literal["suggest", "translate"]):
    q = request.app.state.queue
    check_writing(q, jid)
    info = await writing_source(q, jid, title_fallback=action == "suggest")
    if action == "translate" and not info["description"]:
        raise HTTPException(422, "原视频没有简介，无需翻译。")
    editable(q.get(jid))
    try:
        result = await writing.generate(action, info)
    except translate.DeepSeekError as exc:
        raise HTTPException(502, str(exc)) from None
    folder = q.root / jid
    editable(q.get(jid))
    current = pipeline.cached_source(folder)
    if current is not None and current != info:
        raise HTTPException(409, "原视频信息已更新，请重新生成。")
    writing.remember(folder, info, result)
    return {"source": current, **result}


@router.post("/api/jobs/{jid}/bilibili/cover/youtube")
async def youtube_cover(request: Request, jid: str):
    q = request.app.state.queue
    job = q.get(jid)
    editable(job)
    try:
        await covers.resolve(q.root / jid, job["url"], "youtube")
    except covers.CoverError as exc:
        raise HTTPException(502, str(exc)) from None
    return {"cover": "youtube"}


@router.post("/api/jobs/{jid}/bilibili/cover/custom")
async def custom_cover(request: Request, jid: str):
    q = request.app.state.queue
    job = q.get(jid)
    editable(job)
    try:
        cover = await covers.read_image(request.stream())
    except covers.CoverError as exc:
        raise HTTPException(422, str(exc)) from None
    editable(q.get(jid))
    saved = job.get("bilibili", {}).get("draft", {}).get("cover")
    try:
        return {"cover": covers.stage_custom(q.root / jid, cover, saved)}
    except covers.CoverError as exc:
        raise HTTPException(500, str(exc)) from None


@router.get("/api/jobs/{jid}/bilibili/cover/{key}")
async def preview_cover(request: Request, jid: str, key: covers.CoverKey):
    q = request.app.state.queue
    q.get(jid)
    try:
        cover = await asyncio.to_thread(covers.stored, q.root / jid, key)
    except covers.CoverError as exc:
        raise HTTPException(404, str(exc)) from None
    return Response(content=cover.data, media_type=cover.mime)


@router.post("/api/jobs/{jid}/bilibili/reveal")
async def reveal_export(request: Request, jid: str, cover: covers.CoverKey | None = None):
    q = request.app.state.queue
    job = q.get(jid)
    folder = q.root / jid
    if cover:
        try:
            path = await asyncio.to_thread(covers.for_finder, folder, cover)
        except (covers.CoverError, OSError) as exc:
            raise HTTPException(409, "无法定位封面，请重新选择。") from exc
        return await storage.reveal(path)
    if job["status"] != "done" or not (folder / "final.mp4").is_file():
        raise HTTPException(409, "成片尚未就绪，请导出完成后再试。")
    return await storage.reveal(folder / "final.mp4")


def check_cover(folder, draft):
    if draft.cover != "youtube" and not (folder / f"cover-{draft.cover}").is_file():
        raise HTTPException(422, "找不到自定义封面，请重新上传图片。")


def require_export(folder):
    if not (folder / "final.mp4").is_file():
        raise HTTPException(409, "本地成片已清理，请重新导出后再上传。")


@router.post("/api/jobs/{jid}/bilibili/draft")
async def save_draft(request: Request, jid: str, draft: Draft):
    q = request.app.state.queue
    job = q.get(jid)
    editable(job)
    check_cover(q.root / jid, draft)
    q.persist(job, bilibili={"state": "draft", "draft": draft.model_dump()})
    return job["bilibili"]


@router.post("/api/jobs/{jid}/bilibili/precheck")
async def precheck(request: Request, jid: str, draft: Draft, uid: int, queued: float):
    q = request.app.state.queue
    job = q.get(jid)
    editable(job)
    if job["status"] != "done" or job["queued"] != queued:
        raise HTTPException(409, "导出任务已变化，请重新确认成片。")
    cli = q.publisher.biliup
    folder = q.root / jid
    require_export(folder)
    if jid in q.prechecking:
        raise HTTPException(409, "该稿件正在预检。")
    q.prechecking.add(jid)
    try:
        cli.require_uid(uid)
        payload = draft.payload(job)
        cover = await covers.resolve(folder, job["url"], draft.cover)
        await cli.run(uid, folder / "final.mp4", payload, cover, season=draft.season)
    except (BiliError, covers.CoverError) as exc:
        raise HTTPException(422, str(exc)) from None
    finally:
        q.prechecking.discard(jid)
    editable(q.get(jid))
    if job["status"] != "done" or job["queued"] != queued:
        raise HTTPException(409, "成片已变化，请重新检查。")
    return {"valid": True}


@router.post("/api/jobs/{jid}/bilibili/publish", status_code=202)
async def publish(
    request: Request,
    jid: str,
    draft: Draft,
    mode: Literal["now", "after_export"],
    queued: float,
    provider: Provider = "official",
    uid: int | None = None,
):
    q = request.app.state.queue
    job = q.get(jid)
    editable(job)
    record = {"state": "armed", "draft": draft.model_dump(), "provider": provider}
    if provider == "biliup":
        cli = q.publisher.biliup
        try:
            cli.available()
            cli.require_uid(uid)
            if draft.season and draft.season.uid != uid:
                raise BiliError("草稿中的合集属于其他账号，请重新选择。")
        except BiliError as exc:
            raise HTTPException(409, str(exc)) from None
        record["uid"] = uid
    else:
        if draft.only_self:
            raise HTTPException(409, "仅自己可见只适用于 biliup 个人账号。")
        if draft.season:
            raise HTTPException(409, "合集仅适用于 biliup 个人账号。")
        q.publisher.require_credentials()
    allowed = {"done"} if mode == "now" else {"queued", "running"}
    if job["queued"] != queued or job["status"] not in allowed:
        raise HTTPException(409, "导出任务已变化，请重新确认成片。")
    if mode == "now":
        require_export(q.root / jid)
    check_cover(q.root / jid, draft)
    try:
        draft.payload(job)
    except BiliError as exc:
        raise HTTPException(422, str(exc)) from None
    q.persist(job, bilibili=record)
    if mode == "now":
        q.publisher.start(job)
    return job["bilibili"]


@router.post("/api/jobs/{jid}/bilibili/disarm")
async def disarm(request: Request, jid: str):
    q = request.app.state.queue
    job = q.get(jid)
    if state(job) != "armed":
        raise HTTPException(409, "当前没有等待导出的自动投稿。")
    q.publisher.update(job, **interrupted(job))
    return job["bilibili"]


@router.post("/api/jobs/{jid}/bilibili/season")
async def retry_season(request: Request, jid: str):
    q = request.app.state.queue
    job = q.get(jid)
    ensure_idle(job)
    record = job.get("bilibili", {})
    if (
        state(job) != "submitted"
        or record.get("provider") != "biliup"
        or record.get("season_state") != "pending"
    ):
        raise HTTPException(409, "这条稿件没有待加入的合集。")
    try:
        await q.publisher.join_season(job)
    except BiliError as exc:
        raise HTTPException(409, str(exc)) from None
    return job["bilibili"]


@router.post("/api/jobs/{jid}/bilibili/review")
async def review(request: Request, jid: str):
    q = request.app.state.queue
    job = q.get(jid)
    if state(job) != "submitted":
        raise HTTPException(409, "尚未获得稿件 ID。")
    ensure_idle(job)
    record = job["bilibili"]
    try:
        if record.get("provider") == "biliup":
            result = await q.publisher.biliup.review(record)
        else:
            async with q.publisher.client() as client:
                result = await client.review(record["resource_id"])
    except BiliError as exc:
        raise HTTPException(502, str(exc)) from None
    if q.get(jid)["bilibili"] is not record:
        raise HTTPException(409, "稿件已更新，请重新查询。")
    review = {**result, "at": time.time()}
    q.publisher.update(job, review=review)
    return review


@router.post("/api/jobs/{jid}/bilibili/delete")
async def delete_submission(
    request: Request, jid: str, uid: PositiveInt, confirm: str = Body(embed=True)
):
    q = request.app.state.queue
    job = q.get(jid)
    ensure_idle(job)
    record = job.get("bilibili", {})
    if state(job) != "submitted" or record.get("provider") != "biliup":
        raise HTTPException(409, "仅可删除本任务通过个人账号提交的稿件。")
    vid = record.get("bvid") or f"av{record['aid']}"
    if confirm != vid or uid != record["uid"]:
        raise HTTPException(409, "确认的稿件编号或账号不匹配。")
    title = record["draft"]["title"] or job["title"].strip()
    q.publisher.update(job, deleting=True)
    try:
        await q.publisher.biliup.delete(record, title)
    except BiliError as exc:
        q.publisher.update(job, error=str(exc))
        raise HTTPException(409, str(exc)) from None
    else:
        q.publisher.update(job, state="deleted", deleting=False, error="", season_state=None)
    finally:
        if job["bilibili"].get("deleting"):
            q.publisher.update(job, deleting=False)
    return job["bilibili"]
