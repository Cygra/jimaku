"""Job-local publication covers, independent of the small task list poster."""

import asyncio
import hashlib
from dataclasses import dataclass
from io import BytesIO
from typing import Annotated

import httpx
from PIL import Image
from pydantic import Field

from .config import youtube_url

MAX_BYTES = 5_000_000
CoverKey = Annotated[str, Field(pattern=r"^(youtube|[0-9a-f]{64})$")]


class CoverError(Exception):
    pass


@dataclass(frozen=True, repr=False)
class Cover:
    data: bytes
    format: str

    @property
    def mime(self):
        return "image/" + self.format


async def read_image(stream):
    data = bytearray()
    async for chunk in stream:
        if len(data) + len(chunk) > MAX_BYTES:
            raise CoverError("封面不能超过 5 MB。")
        data.extend(chunk)
    return await asyncio.to_thread(validate, bytes(data))


def validate(data):
    try:
        with Image.open(BytesIO(data), formats=("JPEG", "PNG")) as image:
            if image.width * image.height > 40_000_000:
                raise CoverError("封面超过 4000 万像素，请缩小后重试。")
            if image.width < 960 or image.height < 600:
                raise CoverError("封面至少需要 960 × 600 像素。")
            if getattr(image, "is_animated", False):
                raise CoverError("请选择静态图片。")
            image.load()
            return Cover(data, image.format.lower())
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise CoverError("无法读取封面，请选择有效的 JPEG 或 PNG 图片。") from None


def stored(folder, key: CoverKey):
    try:
        with (folder / f"cover-{key}").open("rb") as file:
            data = file.read(MAX_BYTES + 1)
    except OSError:
        raise CoverError("找不到封面，请重新选择。") from None
    if len(data) > MAX_BYTES or (key != "youtube" and hashlib.sha256(data).hexdigest() != key):
        raise CoverError("封面文件已变化，请重新选择。")
    return validate(data)


def store(folder, key: CoverKey, cover):
    path = folder / f"cover-{key}"
    tmp = path.with_suffix(".tmp")
    try:
        tmp.write_bytes(cover.data)
        tmp.replace(path)
    except OSError:
        raise CoverError("无法保存封面，请检查任务和本机可用空间。") from None


def stage_custom(folder, cover, saved):
    """A preview may replace another preview, but never the saved draft's file."""
    key = hashlib.sha256(cover.data).hexdigest()
    store(folder, key, cover)
    for path in folder.glob("cover-" + "[0-9a-f]" * 64):
        if path.name not in {f"cover-{saved}", f"cover-{key}"}:
            path.unlink(missing_ok=True)
    return key


async def resolve(folder, url, key: CoverKey):
    if key != "youtube":
        return await asyncio.to_thread(stored, folder, key)
    cache = folder / "cover-youtube"
    if cache.is_file():
        try:
            return await asyncio.to_thread(stored, folder, key)
        except CoverError:
            cache.unlink(missing_ok=True)

    # Only use the canonical video ID, never a client-supplied image URL or account headers.
    video = youtube_url(url)[-11:]
    async with httpx.AsyncClient(timeout=8, follow_redirects=False) as http:
        for name in ("maxresdefault", "hq720"):
            try:
                async with http.stream("GET", f"https://i.ytimg.com/vi/{video}/{name}.jpg") as res:
                    res.raise_for_status()
                    cover = await read_image(res.aiter_bytes())
            except (httpx.HTTPError, CoverError):
                continue
            # Concurrent previews and an automatic submission must agree on the same image.
            if cache.is_file():
                return await asyncio.to_thread(stored, folder, key)
            store(folder, key, cover)
            return cover
    raise CoverError("未取得符合要求的 YouTube 高清封面，请重试或上传图片。")
