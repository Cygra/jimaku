import os
import re
import sys
from pathlib import Path
from typing import Literal
from urllib.parse import parse_qs, urlsplit

from dotenv import dotenv_values
from pydantic import BaseModel, ConfigDict, Field, field_validator

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
BIN = Path(sys.executable).parent
PATH = os.pathsep.join([str(BIN), os.environ.get("PATH", "")])
MODELS = {name: ROOT / f"models/ggml-{name}-q5_1.bin" for name in ("small", "base")}
MODELS["turbo"] = ROOT / "models/ggml-large-v3-turbo-q5_0.bin"


def key():
    return (
        os.environ.get("DEEPSEEK_API_KEY")
        or dotenv_values(ROOT / ".env").get("DEEPSEEK_API_KEY")
        or ""
    ).strip()


def youtube_url(value: str):
    value = value.strip()
    if "://" not in value:
        value = "https://" + value
    url = urlsplit(value)
    host = url.netloc.lower()
    path = url.path.rstrip("/")
    video = ""
    if host == "youtu.be":
        video = path[1:]
    elif host in (
        "youtube.com",
        "www.youtube.com",
        "m.youtube.com",
        "music.youtube.com",
    ):
        if path == "/watch":
            video = parse_qs(url.query).get("v", [""])[0]
        elif re.fullmatch(r"/(shorts|embed|live)/[^/]+", path):
            video = path.split("/")[-1]
    if url.scheme not in ("http", "https") or not re.fullmatch(r"[a-zA-Z0-9_-]{11}", video):
        raise ValueError("请提供单个 YouTube 视频链接")
    return "https://www.youtube.com/watch?v=" + video


class Style(BaseModel):
    model_config = ConfigDict(extra="forbid")
    position: Literal["band", "bottom", "top", "soft"] = "band"
    size: Literal["normal", "large", "xl"] = "large"
    encoding: Literal["fast", "hardware", "quality"] = "fast"


class JobSpec(Style):
    url: str = Field(max_length=2048)
    model: Literal["small", "base", "turbo"] = "small"
    language: Literal["dual", "zh", "ja"] = "dual"
    reuse_from: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    _validate_url = field_validator("url")(youtube_url)


class Edit(BaseModel):
    ja: str = Field(max_length=1000)
    zh: str = Field(default="", max_length=1000)


class Render(Style):
    lines: list[Edit] = Field(max_length=50000)
