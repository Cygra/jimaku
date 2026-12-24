import asyncio
import json
import os
import re
import signal
import sys
import time
from collections import deque
from dataclasses import asdict
from pathlib import Path

from .config import MODELS, PATH
from .subtitles import Cue, layout, parse_srt, srt, vtt
from .translate import save, translate


class CommandError(RuntimeError):
    pass


async def run(folder, *args, line=None):
    """Own the process group so a cancelled download also stops its merger."""
    env = {
        k: v
        for k, v in os.environ.items()
        if k
        in {
            "HOME",
            "LANG",
            "LC_ALL",
            "TMPDIR",
            "SSL_CERT_FILE",
            "USER",
            "XDG_CACHE_HOME",
        }
        or k.lower() in ("http_proxy", "https_proxy", "all_proxy", "no_proxy")
    }
    env.update(PATH=PATH, DENO_NO_UPDATE_CHECK="1", NO_COLOR="1")
    proc = await asyncio.create_subprocess_exec(
        *map(str, args),
        cwd=folder,
        env=env,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
        stdin=asyncio.subprocess.DEVNULL,
        start_new_session=True,
        limit=1024 * 1024,
    )
    tail = deque(maxlen=None if args[0] == "ffprobe" else 24)
    try:
        async for raw in proc.stdout:
            text = raw.decode(errors="replace").strip()
            tail.append(text)
            if line:
                line(text)
        code = await proc.wait()
    finally:
        if proc.returncode is None:
            for sig in (signal.SIGTERM, signal.SIGKILL):
                try:
                    os.killpg(proc.pid, sig)
                except ProcessLookupError:
                    break
                try:
                    await asyncio.wait_for(proc.communicate(), 3)
                    break
                except TimeoutError:
                    continue
    if code:
        error = next((s for s in reversed(tail) if "ERROR:" in s), "\n".join(tail)[-500:])
        error = re.sub(r"https?://\S+", "[链接]", error)
        raise CommandError(f"{Path(args[0]).name} 退出码 {code} · {error}")
    return "\n".join(tail)


async def probe(path):
    data = json.loads(
        await run(
            path.parent,
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "stream=codec_type,codec_name,width,height:format=duration",
            "-of",
            "json",
            path.name,
        )
    )
    streams = {s["codec_type"]: s for s in data["streams"]}
    if not {"video", "audio"} <= streams.keys():
        raise ValueError("音视频轨不全，请检查源视频。")
    v = streams["video"]
    seconds = float(data["format"]["duration"])
    if seconds <= 0:
        raise ValueError("视频时长无效。")
    return {
        "kbps": path.stat().st_size * 8 / seconds / 1000,
        "w": v["width"],
        "h": v["height"],
        "duration": seconds,
        "video": v["codec_name"],
        "audio": streams["audio"]["codec_name"],
        "sub": "subtitle" in streams,
    }


async def download(folder, job, update, progress):
    tmp = folder / "fetch"
    tmp.mkdir(exist_ok=True)

    def handle(line):
        if line.startswith("TITLE "):
            update(title=json.loads(line[6:]))
        if m := re.match(r"DL (\S+) +([\d.]+)%", line):
            audio = m[1] == "none"
            progress((0.86 if audio else 0) + float(m[2]) / 100 * (0.11 if audio else 0.86))

    fmt = "bv[height<=1080][vcodec^=avc1]+ba[ext=m4a]/b[height<=1080][ext=mp4]/bv[height<=1080]+ba/b[height<=1080]/bv+ba/b"
    await run(
        tmp,
        sys.executable,
        "-m",
        "yt_dlp",
        "--ignore-config",
        "--no-playlist",
        "--no-simulate",
        "--match-filter",
        "!is_live & live_status!=?is_upcoming",
        "--no-colors",
        "--newline",
        "--progress",
        "--progress-delta",
        "0.8",
        "--progress-template",
        "download:DL %(info.vcodec)s %(progress._percent_str)s",
        "--print",
        "before_dl:TITLE %(title)j",
        "--socket-timeout",
        "20",
        "--retries",
        "3",
        "--concurrent-fragments",
        "4",
        "-f",
        fmt,
        "--merge-output-format",
        "mkv",
        "--remux-video",
        "mkv",
        "-o",
        "video.%(ext)s",
        job["url"],
        line=handle,
    )
    source = tmp / "video.mkv"
    if not source.exists():
        raise ValueError("未获得视频，请确认链接可用且不是直播或预告。")
    await probe(source)
    source.replace(folder / "source.mkv")


FF = (
    "ffmpeg",
    "-nostdin",
    "-hide_banner",
    "-y",
    "-v",
    "error",
    "-nostats",
    "-progress",
    "pipe:1",
)


def ff_progress(duration, progress):
    def handle(line):
        if m := re.match("out_time_us=(\\d+)", line):
            progress(min(0.995, int(m[1]) / 1_000_000 / duration))

    return handle


async def encode(folder, job, info, extra, update, progress):
    w, h = info["w"], info["h"] + extra
    soft = job["position"] == "soft"
    input_args = [*FF, "-i", "source.mkv"]
    if soft:
        input_args += ["-i", "subtitles.srt"]
    input_args += [
        "-map",
        "0:v:0",
        "-map",
        "0:a:0",
        "-map_metadata",
        "-1",
        "-map_chapters",
        "-1",
    ]
    if soft:
        input_args += [
            "-map",
            "1:0",
            "-c:s",
            "mov_text",
            "-disposition:s:0",
            "default",
            "-metadata:s:s:0",
            "language=" + ("jpn" if job["language"] == "ja" else "zho"),
        ]
    else:
        filters = (f"pad=iw:ih+{extra}:0:0:color=0x10151E," if extra else "") + "ass=audio.ass"
        input_args += ["-vf", filters]
    audio = ["-c:a", "copy"] if info["audio"] == "aac" else ["-c:a", "aac", "-b:a", "192k"]
    # Keep enough headroom for subtitles without using 1080p action-scene rates for a lecture.
    bitrate = round(max(800, min(20000, w * h * 0.005, max(w * h * 0.00165, info["kbps"] * 1.65))))
    encoders = [
        (
            "VideoToolbox",
            [
                "-c:v",
                "h264_videotoolbox",
                "-allow_sw",
                "0",
                "-b:v",
                f"{bitrate}k",
                "-profile:v",
                "high",
                "-pix_fmt",
                "yuv420p",
            ],
        ),
        (
            "x264",
            [
                "-c:v",
                "libx264",
                "-crf",
                "19",
                "-preset",
                "veryfast",
                "-pix_fmt",
                "yuv420p",
            ],
        ),
    ]
    if soft and info["video"] == "h264":
        encoders = [("直接封装", ["-c:v", "copy"])]
    for name, opts in encoders:
        update(encoder=name)
        try:
            await run(
                folder,
                *input_args,
                *opts,
                *audio,
                "-movflags",
                "+faststart",
                "building.mp4",
                line=ff_progress(info["duration"], progress),
            )
            out = await probe(folder / "building.mp4")
            if (
                abs(out["duration"] - info["duration"]) > max(1, info["duration"] * 0.002)
                or (soft and not out["sub"])
                or out["h"] != h
                or out["w"] != w
            ):
                raise ValueError("成片时长、尺寸或字幕轨校验失败。")
            (folder / "building.mp4").replace(folder / "final.mp4")
            return
        except CommandError:
            if name != "VideoToolbox":
                raise
            update(note="硬件编码不可用，已切换到 x264。")


async def pipeline(folder, job, update):
    start = 0
    stage = ""

    def begin(name):
        nonlocal stage, start
        stage = name
        start = time.monotonic()
        update(stage=stage, percent=0)

    def progress(fraction):
        value = min(int(fraction * 100), 99)
        if value > job["percent"]:
            update(percent=value)

    def end():
        update(
            times={**job["times"], stage: round(time.monotonic() - start, 2)},
            percent=100,
        )

    source = folder / "source.mkv"
    if not source.exists():
        begin("download")
        await download(folder, job, update, progress)
        end()
    info = await probe(source)
    seconds = info["duration"]
    update(duration=seconds, resolution=f"{info['w']} × {info['h']}")
    if not (folder / "poster.jpg").exists():
        try:
            await run(
                folder,
                "ffmpeg",
                "-nostdin",
                "-loglevel",
                "error",
                "-y",
                "-ss",
                str(min(seconds / 4, 2)),
                "-i",
                "source.mkv",
                "-frames:v",
                "1",
                "-vf",
                "scale=320:-2",
                "-q:v",
                "3",
                "preview.jpg",
            )
            (folder / "preview.jpg").replace(folder / "poster.jpg")
        except (CommandError, FileNotFoundError):
            pass  # A missing poster should never prevent processing a video.
    audio = folder / "speech.wav"
    raw = folder / "recognition.srt"
    if not raw.exists():
        if not audio.exists():
            begin("extract")
            await run(
                folder,
                *FF,
                "-i",
                "source.mkv",
                "-map",
                "0:a:0",
                "-vn",
                "-ac",
                "1",
                "-ar",
                "16000",
                "-c:a",
                "pcm_s16le",
                "tmp.wav",
                line=ff_progress(seconds, progress),
            )
            (folder / "tmp.wav").replace(audio)
            end()
        begin("transcribe")

        def asr(line):
            if m := re.search(r"progress =\s*(\d+)%", line):
                progress(int(m[1]) / 100)

        model = MODELS[job["model"]]
        if not model.is_file():
            raise RuntimeError("缺少本地模型，请运行 ./setup.sh 后重试。")
        await run(
            folder,
            "whisper-cli",
            "-t",
            "4",
            "-bo",
            "1",
            "-bs",
            "1",
            "-nf",
            "-pp",
            "-osrt",
            "-l",
            "ja",
            "-m",
            model,
            "-of",
            "whisper",
            "-f",
            audio.name,
            line=asr,
        )
        parse_srt((folder / "whisper.srt").read_text(), seconds)
        (folder / "whisper.srt").replace(raw)
        end()
    audio.unlink(missing_ok=True)
    saved = folder / "lines.json"
    lang = job["language"]
    if saved.exists():
        cues = [Cue(**row) for row in json.loads(saved.read_text())]
    else:
        cues = parse_srt(raw.read_text(), seconds)
        save(folder / "audio.srt", srt(cues, "ja"))
        if lang != "ja":
            begin("translate")
            await translate(cues, folder, progress)
            end()
        save(saved, json.dumps([asdict(c) for c in cues], ensure_ascii=False))
    begin("style")
    save(folder / "audio.srt", srt(cues, "ja"))
    if lang != "ja":
        save(folder / "zh.srt", srt(cues, "zh"))
    ass, extra, pages = layout(cues, info["w"], info["h"], lang, job["size"], job["position"])
    save(folder / "audio.ass", ass)
    save(folder / "subtitles.srt", srt(pages, lang))
    if job["position"] == "soft":
        save(folder / "preview.vtt", vtt(pages, lang))
    end()
    begin("encode")
    await encode(folder, job, info, extra, update, progress)
    end()
