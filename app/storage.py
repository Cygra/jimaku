"""Local media only. Never accept arbitrary paths or follow links into another task."""

import asyncio
import shutil
import sys
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

GROUPS = {
    "source": ("source.mkv",),
    "export": ("final.mp4",),
    "cache": ("speech.wav", "building.mp4", "early-audio", "fetch"),
}


async def reveal(path):
    """Only called with a job file selected by the server."""
    if path.parent.is_symlink() or path.is_symlink() or not path.is_file():
        raise HTTPException(404, "文件不存在或已被移走，请刷新后重试。")
    if sys.platform != "darwin":
        raise HTTPException(409, "在 Finder 中显示文件需要 macOS。")
    try:
        proc = await asyncio.create_subprocess_exec("/usr/bin/open", "-R", str(path))
        if await proc.wait() == 0:
            return {"ok": True}
    except OSError:
        pass
    raise HTTPException(500, "无法打开 Finder，请检查本机任务目录。")


class Cleanup(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    queued: float
    groups: list[Literal["source", "export", "cache"]] = Field(min_length=1, max_length=3)


def media(folder):
    for group, names in GROUPS.items():
        for name in names:
            path = folder / name
            if path.is_symlink():
                continue
            if name == "fetch" and path.is_dir():
                for part in path.iterdir():
                    if not part.is_symlink() and part.is_file():
                        yield group, part
            elif path.is_file():
                yield group, path


def usage(folder):
    result = {key: {"size": 0, "shared": 0} for key in GROUPS}
    for group, path in media(folder):
        info = path.stat()
        result[group]["size"] += info.st_size
        if info.st_nlink > 1:
            result[group]["shared"] += info.st_size
    return result


def clean(folder, groups):
    try:
        for group, path in media(folder):
            if group in groups:
                path.unlink(missing_ok=True)
    except OSError:
        raise HTTPException(500, "部分文件未清理，请刷新列表并检查目录权限。") from None


def remove(folder):
    try:
        shutil.rmtree(folder)
    except OSError:
        raise HTTPException(500, "任务目录未完全删除，请检查目录权限。") from None
