"""Per-export, opt-in publication. The export's own status is never changed here."""

import asyncio
import sys
from contextlib import asynccontextmanager
from typing import Literal

import httpx
from fastapi import APIRouter, HTTPException, Request, Response

from . import config, covers, pipeline, translate, writing
from .bilibili import BiliError, Client, Credentials, Draft, Rejected, plan

router = APIRouter()
BUSY = {"checking", "uploading_cover", "uploading", "merging", "submitting"}
UNCERTAIN = "提交结果未知，请先在 B 站创作中心核对稿件，避免重复投稿。"


def state(job):
    return job.get("bilibili", {}).get("state")


def interrupted(job):
    previous = state(job)
    if previous == "armed":
        return {"state": "draft", "error": "自动投稿已取消。"}
    if previous == "submitting":
        return {"state": "unknown", "error": UNCERTAIN}
    if previous in BUSY:
        return {"state": "failed", "error": "上次上传中断，可重新投稿。"}
    return {}


def ensure_idle(job):
    if state(job) in BUSY:
        raise HTTPException(409, "正在向 B 站投稿，请等待结束。")


class Publisher:
    def __init__(self, queue):
        self.queue = queue
        self.credentials = Credentials.load()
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
        self.queue.persist(job, bilibili={**job["bilibili"], **changes})

    def start(self, job):
        self.update(job, state="checking")
        task = asyncio.create_task(self.publish(job))
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    async def close(self):
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)

    async def publish(self, job):
        try:
            async with self.slot, self.client() as client:
                folder = self.queue.root / job["id"]
                draft = Draft(**job["bilibili"]["draft"])
                payload = draft.payload(job)
                cover = await covers.resolve(folder, job["url"], draft.cover)
                resource = await client.publish(
                    folder / "final.mp4",
                    payload,
                    cover,
                    lambda **kw: self.update(job, **kw),
                )
                self.update(job, state="submitted", resource_id=resource)
        except Rejected as exc:
            self.update(job, state="failed", error=str(exc))
        except (Exception, asyncio.CancelledError) as exc:
            if state(job) == "submitting" or isinstance(exc, asyncio.CancelledError):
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


@router.get("/api/jobs/{jid}/bilibili")
async def inspect_export(request: Request, jid: str):
    """Offline even when configured. No implicit contact with Bilibili."""
    q = request.app.state.queue
    job = q.get(jid)
    folder = q.root / jid
    source = pipeline.cached_source(folder)
    result = {
        "configured": bool(q.publisher.credentials),
        "finder": sys.platform == "darwin",
        "template": writing.load_template(q.root),
        "source": source,
        "writing": writing.cached(folder, source or {"title": job["title"], "description": ""}),
    }
    if job["status"] == "done":
        try:
            result["media"] = await plan(q.root / jid / "final.mp4")
        except BiliError as exc:
            result["error"] = str(exc)
    return result


@router.post("/api/bilibili/categories")
async def categories(request: Request):
    try:
        async with request.app.state.queue.publisher.client() as client:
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


@router.post("/api/jobs/{jid}/bilibili/deepseek/{action}")
async def write_copy(request: Request, jid: str, action: Literal["suggest", "translate"]):
    q = request.app.state.queue
    job = q.get(jid)
    editable(job)
    if not config.key():
        raise HTTPException(409, "请在项目 .env 中设置 DEEPSEEK_API_KEY 后重试。")
    try:
        info = await original(q, jid)
    except HTTPException as exc:
        if exc.status_code != 502 or action != "suggest" or not job["title"]:
            raise
        info = {"title": job["title"], "description": ""}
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
async def preview_cover(request: Request, jid: str, key: covers.CoverKey, download: bool = False):
    q = request.app.state.queue
    q.get(jid)
    try:
        cover = await asyncio.to_thread(covers.stored, q.root / jid, key)
    except covers.CoverError as exc:
        raise HTTPException(404, str(exc)) from None
    headers = {}
    if download:
        extension = "png" if cover.format == "png" else "jpg"
        headers["Content-Disposition"] = f'attachment; filename="jimaku-{jid[:8]}.{extension}"'
    return Response(content=cover.data, media_type=cover.mime, headers=headers)


@router.post("/api/jobs/{jid}/bilibili/reveal")
async def reveal_export(request: Request, jid: str):
    """Reveal this finished local export without duplicating a large MP4."""
    q = request.app.state.queue
    job = q.get(jid)
    video = q.root / jid / "final.mp4"
    if job["status"] != "done" or not video.is_file():
        raise HTTPException(409, "成片尚未就绪，请导出完成后再试。")
    if sys.platform != "darwin":
        raise HTTPException(409, "当前系统请使用下载成片。")
    try:
        proc = await asyncio.create_subprocess_exec("/usr/bin/open", "-R", str(video))
        if await proc.wait() == 0:
            return {"ok": True}
    except OSError:
        pass
    raise HTTPException(500, "无法在 Finder 中定位，请使用下载成片。")


def check_cover(folder, draft):
    if draft.cover != "youtube" and not (folder / f"cover-{draft.cover}").is_file():
        raise HTTPException(422, "找不到自定义封面，请重新上传图片。")


@router.post("/api/jobs/{jid}/bilibili/draft")
async def save_draft(request: Request, jid: str, draft: Draft):
    q = request.app.state.queue
    job = q.get(jid)
    editable(job)
    check_cover(q.root / jid, draft)
    q.persist(job, bilibili={"state": "draft", "draft": draft.model_dump()})
    return job["bilibili"]


@router.post("/api/jobs/{jid}/bilibili/publish", status_code=202)
async def publish(
    request: Request, jid: str, draft: Draft, mode: Literal["now", "after_export"], queued: float
):
    q = request.app.state.queue
    job = q.get(jid)
    editable(job)
    q.publisher.require_credentials()
    allowed = {"done"} if mode == "now" else {"queued", "running"}
    if job["queued"] != queued or job["status"] not in allowed:
        raise HTTPException(409, "导出任务已变化，请重新确认成片。")
    check_cover(q.root / jid, draft)
    try:
        draft.payload(job)
    except BiliError as exc:
        raise HTTPException(422, str(exc)) from None
    q.persist(job, bilibili={"state": "armed", "draft": draft.model_dump()})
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


@router.post("/api/jobs/{jid}/bilibili/review")
async def review(request: Request, jid: str):
    q = request.app.state.queue
    job = q.get(jid)
    if state(job) != "submitted":
        raise HTTPException(409, "尚未获得稿件 ID。")
    try:
        async with q.publisher.client() as client:
            return await client.review(job["bilibili"]["resource_id"])
    except BiliError as exc:
        raise HTTPException(502, str(exc)) from None
