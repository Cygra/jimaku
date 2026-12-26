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
Model = Literal["doubao", "doubao-tos", "small", "base", "turbo"]


def _secret(name):
    return (os.environ.get(name) or dotenv_values(ROOT / ".env").get(name) or "").strip()


def key():
    return _secret("DEEPSEEK_API_KEY")


def doubao_key():
    return _secret("DOUBAO_API_KEY")


def tos_settings():
    local = dotenv_values(ROOT / ".env")
    return {
        name: (os.environ.get(name) or local.get(name) or "").strip()
        for name in ("TOS_BUCKET", "TOS_REGION", "TOS_ACCESS_KEY_ID", "TOS_SECRET_ACCESS_KEY")
    }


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
    size: Literal["small", "normal", "large", "xl"] = "large"
    encoding: Literal["fast", "hardware", "quality"] = "fast"


class JobSpec(Style):
    url: str = Field(max_length=2048)
    model: Model = "doubao-tos"
    language: Literal["dual", "zh", "ja"] = "dual"
    reuse_from: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    _validate_url = field_validator("url")(youtube_url)


class Edit(BaseModel):
    ja: str = Field(max_length=1000)
    zh: str = Field(default="", max_length=1000)


class Render(Style):
    lines: list[Edit] = Field(max_length=50000)
