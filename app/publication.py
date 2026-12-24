"""Per-export, opt-in publication. The export's own status is never changed here."""

import asyncio
from contextlib import asynccontextmanager
from typing import Literal

import httpx
from fastapi import APIRouter, HTTPException, Request, Response

from . import covers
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
    result = {"configured": bool(q.publisher.credentials)}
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
