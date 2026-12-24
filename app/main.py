import asyncio
import fcntl
import json
import os
import shutil
import time
from contextlib import asynccontextmanager, suppress
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import publication
from .config import DATA, MODELS, PATH, ROOT, JobSpec, Render, key
from .pipeline import SOURCE_FILE, pipeline
from .subtitles import clean
from .translate import save

FILES = ("final.mp4", "audio.srt", "zh.srt", "audio.ass", "subtitles.srt")
TERMINAL = {"done", "failed", "cancelled"}


class Queue:
    """One event loop owns all writes. One worker keeps the laptop responsive."""

    def __init__(self, root):
        self.root = root
        self.jobs = {}
        self.todo = asyncio.Queue()
        self.running = None
        self.closing = False
        self.publisher = publication.Publisher(self)

    def persist(self, job, **changes):
        if changes.get("status") in ("failed", "cancelled") and publication.state(job) == "armed":
            changes["bilibili"] = {**job["bilibili"], **publication.interrupted(job)}
        job.update(changes)
        save(self.root / job["id"] / "job.json", json.dumps(job, ensure_ascii=False))

    def restore(self):
        for path in self.root.glob("*/job.json"):
            job = json.loads(path.read_text())
            if job["id"] != path.parent.name:
                continue
            self.jobs[job["id"]] = job
            if changes := publication.interrupted(job):
                self.publisher.update(job, **changes)
            if job["status"] in ("running", "stopping"):
                self.persist(job, status="failed", error="上次服务中断，可从已完成的步骤继续。")
        for j in sorted(self.jobs.values(), key=lambda j: j["queued"]):
            if j["status"] == "queued":
                self.todo.put_nowait((j["id"], j["queued"]))

    def get(self, jid):
        if jid not in self.jobs:
            raise HTTPException(404, "找不到任务")
        return self.jobs[jid]

    def enqueue(self, job, **options):
        self.persist(
            job,
            **options,
            status="queued",
            error="",
            note="",
            stage="",
            active={},
            intervals={},
            percent=0,
            queued=time.time(),
            started=None,
            ended=None,
            encoder="",
        )
        self.todo.put_nowait((job["id"], job["queued"]))
        return job

    def create(self, spec):
        previous = self.get(spec.reuse_from) if spec.reuse_from else None
        if previous and (previous["url"] != spec.url or not self.view(previous)["reusable"]):
            raise HTTPException(409, "所选源片已不可用，请刷新后重新选择。")
        jid = uuid4().hex
        folder = self.root / jid
        folder.mkdir(mode=0o700)
        job = dict(
            **spec.model_dump(),
            id=jid,
            title="",
            created=time.time(),
            times={},
            duration=0,
            resolution="",
        )
        if previous:
            # Link immutable files at enqueue time. Deleting the older task later
            # cannot break a queued job, and manual edits never leak into it.
            old = self.root / previous["id"]
            parts = ["source.mkv"]
            parts.extend(name for name in ("poster.jpg", SOURCE_FILE) if (old / name).is_file())
            job["title"] = previous["title"]
            job["reused"] = ["download"]
            if previous["model"] == job["model"] and (old / "recognition.srt").is_file():
                job["reused"].extend(["extract", "transcribe"])
                parts.append("recognition.srt")
                if job["language"] != "ja":
                    parts.extend(path.name for path in old.glob("zh-*.json"))
            try:
                for name in parts:
                    (folder / name).hardlink_to(old / name)
            except OSError as exc:
                shutil.rmtree(folder)
                raise HTTPException(409, "无法复用本地文件，请取消勾选后重新下载。") from exc
        self.jobs[jid] = job
        return self.enqueue(job)

    async def worker(self):
        while not self.closing:
            jid, attempt = await self.todo.get()
            try:
                job = self.jobs.get(jid)
                if not job or job["status"] != "queued" or job["queued"] != attempt:
                    continue
                folder = self.root / jid
                self.persist(job, status="running", started=time.time())
                self.running = asyncio.create_task(
                    pipeline(folder, job, lambda current=job, **kw: self.persist(current, **kw))
                )
                try:
                    await self.running
                except asyncio.CancelledError:
                    state = "failed" if self.closing else "cancelled"
                    self.persist(
                        job,
                        status=state,
                        ended=time.time(),
                        error="服务中断，可继续。" if self.closing else "",
                    )
                except Exception as e:
                    self.persist(
                        job,
                        status="failed",
                        ended=time.time(),
                        error=str(e)[:750] or type(e).__name__,
                    )
                else:
                    self.persist(job, status="done", ended=time.time(), percent=100)
                    if publication.state(job) == "armed":
                        self.publisher.start(job)
                finally:
                    self.running = None
                    (folder / "building.mp4").unlink(missing_ok=True)
            finally:
                self.todo.task_done()

    def cancel(self, jid):
        job = self.get(jid)
        if job["status"] == "queued":
            self.persist(job, status="cancelled", ended=time.time())
        elif job["status"] == "running" and self.running and not self.running.done():
            self.persist(job, status="stopping")
            self.running.cancel()
        else:
            raise HTTPException(409, "任务状态已变化，请刷新")
        return job

    def view(self, job):
        folder = self.root / job["id"]
        return {
            **job,
            "active": job.get("active", {}) if job["status"] == "running" else {},
            "poster": (folder / "poster.jpg").is_file(),
            "reusable": job["status"] in TERMINAL and (folder / "source.mkv").is_file(),
            "files": [f for f in FILES if (folder / f).is_file()],
            "editable": (folder / "lines.json").exists() and job["status"] in TERMINAL,
        }


@asynccontextmanager
async def lifespan(app):
    os.umask(0o077)
    DATA.mkdir(exist_ok=True)
    with (DATA / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        q = Queue(DATA)
        app.state.queue = q
        q.restore()
        task = asyncio.create_task(q.worker())
        try:
            yield
        finally:
            q.closing = True
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
            await q.publisher.close()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(publication.router)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])


@app.middleware("http")
async def local_only(request: Request, call_next):
    if request.method not in ("GET", "HEAD"):
        origin = request.headers.get("origin")
        if request.headers.get("x-jimaku") != "1" or (
            origin and origin != "http://" + request.headers["host"]
        ):
            return JSONResponse({"detail": "请从本机管理页面操作"}, 403)
    result = await call_next(request)
    result.headers["Content-Security-Policy"] = (
        "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'"
    )
    result.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    result.headers["X-Content-Type-Options"] = "nosniff"
    result.headers["Cache-Control"] = "no-store"
    return result


@app.get("/api/status")
async def status():
    bins = ["ffmpeg", "ffprobe", "whisper-cli", "deno"]
    return {
        "key": bool(key()),
        "missing": [b for b in bins if not shutil.which(b, path=PATH)]
        + [m.name for m in MODELS.values() if not m.exists()],
        "free": round(shutil.disk_usage(DATA).free / 2**30, 1),
        "native": str(shutil.which("whisper-cli", path=PATH)).startswith(str(ROOT / ".venv")),
    }


@app.get("/api/jobs")
async def jobs():
    q = app.state.queue
    return [q.view(j) for j in sorted(q.jobs.values(), key=lambda j: -j["queued"])]


@app.post("/api/jobs", status_code=201)
async def create(spec: JobSpec):
    return app.state.queue.create(spec)


@app.post("/api/jobs/{jid}/cancel")
async def cancel(jid: str):
    return app.state.queue.cancel(jid)


@app.post("/api/jobs/{jid}/retry")
async def retry(jid: str):
    q = app.state.queue
    job = q.get(jid)
    if job["status"] not in ("failed", "cancelled"):
        raise HTTPException(409, "仅可重试失败或取消的任务")
    return q.enqueue(job)


@app.get("/api/jobs/{jid}/lines")
async def lines(jid: str):
    q = app.state.queue
    job = q.get(jid)
    if not q.view(job)["editable"]:
        raise HTTPException(409, "字幕暂不可编辑")
    return json.loads((q.root / jid / "lines.json").read_text())


@app.post("/api/jobs/{jid}/render")
async def render(jid: str, spec: Render):
    q = app.state.queue
    rows = await lines(jid)
    job = q.get(jid)
    publication.ensure_idle(job)
    if len(rows) != len(spec.lines):
        raise HTTPException(422, "字幕条数不匹配")
    for row, edit in zip(rows, spec.lines, strict=False):
        ja, zh = clean(edit.ja), clean(edit.zh)
        if not ja and not zh:
            row["omit"] = True
            continue
        if not ja or (job["language"] != "ja" and not zh):
            raise HTTPException(422, "字幕不能为空")
        row.update(ja=ja, zh=zh)
    rows = [r for r in rows if not r.get("omit")]
    if not rows:
        raise HTTPException(422, "请保留至少一句字幕")
    save(q.root / jid / "lines.json", json.dumps(rows, ensure_ascii=False))
    return q.enqueue(
        job,
        position=spec.position,
        size=spec.size,
        encoding=spec.encoding,
        times={s: t for s, t in job["times"].items() if s not in ("style", "encode")},
    )


@app.delete("/api/jobs/{jid}")
async def remove(jid: str):
    q = app.state.queue
    job = q.get(jid)
    publication.ensure_idle(job)
    if job["status"] not in TERMINAL:
        raise HTTPException(409, "请先取消任务")
    shutil.rmtree(q.root / jid)
    del q.jobs[jid]
    return {"ok": True}


@app.get("/api/jobs/{jid}/subtitles.vtt")
async def track(jid: str):
    q = app.state.queue
    job = q.get(jid)
    path = q.root / jid / "preview.vtt"
    if job["position"] != "soft" or not path.is_file():
        raise HTTPException(404, "无软字幕")
    return FileResponse(path, media_type="text/vtt")


@app.get("/api/jobs/{jid}/poster")
async def poster(jid: str):
    q = app.state.queue
    if not q.view(q.get(jid))["poster"]:
        raise HTTPException(404, "预览图尚未生成")
    return FileResponse(q.root / jid / "poster.jpg", media_type="image/jpeg")


@app.get("/api/jobs/{jid}/files/{filename}")
async def download(jid: str, filename: str, inline: bool = False):
    q = app.state.queue
    job = q.get(jid)
    if filename not in q.view(job)["files"]:
        raise HTTPException(404, "未生成该文件")
    return FileResponse(
        q.root / jid / filename,
        filename=job["url"][-11:] + "-" + filename,
        media_type="video/mp4" if filename == "final.mp4" else "application/octet-stream",
        content_disposition_type="inline" if inline and filename == "final.mp4" else "attachment",
    )


app.mount("/", StaticFiles(directory=ROOT / "static", html=True), name="ui")
