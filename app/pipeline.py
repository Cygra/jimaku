import asyncio
import json
import math
import os
import re
import signal
import sys
import time
import wave
from collections import deque
from dataclasses import asdict
from pathlib import Path

from . import covers, doubao, recording
from .config import MODELS, PATH, youtube_url
from .progress import Progress
from .subtitles import Cue, append_cue, layout, parse_srt, srt, vtt
from .translate import BATCH_SIZE, save, translate, translation_client


class CommandError(RuntimeError):
    pass


SOURCE_PRINT = "SOURCE %(.{title,description,channel,uploader,tags,categories})j"
SOURCE_FILE = "source-info.json"


def parse_source(text):
    data = json.loads(text)
    if not isinstance(data, dict) or not isinstance(data.get("title"), str):
        raise ValueError("缺少视频标题")
    description = data.get("description") or ""
    if not isinstance(description, str):
        raise ValueError("视频简介格式无效")
    info = {"title": data["title"].strip(), "description": description.strip()}
    channel = data.get("channel") or data.get("uploader")
    if isinstance(channel, str) and channel.strip():
        info["channel"] = channel.strip()[:150]
    for field, limit in (("tags", 20), ("categories", 5)):
        values = data.get(field)
        if isinstance(values, list):
            names = [v.strip()[:80] for v in values if isinstance(v, str) and v.strip()]
            if names:
                info[field] = names[:limit]
    return info


def cached_source(folder):
    try:
        return parse_source((folder / SOURCE_FILE).read_text())
    except (OSError, ValueError):
        return None


async def source_info(folder, url, *, refresh=False):
    """Older jobs can fetch metadata without downloading media a second time."""
    if not refresh and (info := cached_source(folder)):
        return info
    async with asyncio.timeout(45):
        output = await run(
            folder,
            sys.executable,
            "-m",
            "yt_dlp",
            "--ignore-config",
            "--no-playlist",
            "--skip-download",
            "--ignore-no-formats-error",
            "--no-warnings",
            "--socket-timeout",
            "12",
            "--retries",
            "1",
            "--extractor-retries",
            "1",
            "--print",
            SOURCE_PRINT,
            youtube_url(url),
        )
    for line in output.splitlines():
        if line.startswith("SOURCE "):
            info = parse_source(line[7:])
            save(folder / SOURCE_FILE, json.dumps(info, ensure_ascii=False))
            return info
    raise ValueError("未取得视频信息")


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
            "stream=codec_type,codec_name,width,height,avg_frame_rate,channels,sample_rate,"
            "bit_rate:format=duration",
            "-of",
            "json",
            path.name,
        )
    )
    streams = {s["codec_type"]: s for s in data["streams"]}
    if not {"video", "audio"} <= streams.keys():
        raise ValueError("音视频轨不全，请检查源视频。")
    v = streams["video"]
    a = streams["audio"]
    seconds = float(data["format"]["duration"])
    if seconds <= 0:
        raise ValueError("视频时长无效。")
    return {
        "kbps": path.stat().st_size * 8 / seconds / 1000,
        "w": v["width"],
        "h": v["height"],
        "duration": seconds,
        "video": v["codec_name"],
        "audio": a["codec_name"],
        "fps": v.get("avg_frame_rate"),
        "channels": int(a.get("channels") or 0),
        "sample_rate": int(a.get("sample_rate") or 0),
        "audio_bps": int(a.get("bit_rate") or 0),
        "sub": "subtitle" in streams,
    }


async def download(folder, job, update, progress, ready):
    tmp = folder / "fetch"
    tmp.mkdir(exist_ok=True)
    poster = None

    def handle(line):
        nonlocal poster
        if line.startswith("SOURCE "):
            try:
                info = parse_source(line[7:])
            except ValueError:
                return  # Metadata can be recovered later without interrupting the video.
            update(title=info["title"])
            save(folder / SOURCE_FILE, json.dumps(info, ensure_ascii=False))
            if poster is None and not (folder / "poster.jpg").exists():
                poster = asyncio.create_task(covers.fetch_poster(folder, job["url"]))
        if m := re.fullmatch(r'DL (\S+) (\S+) "([^"]+)"\s+(\S+)(?: (\S+))?', line):
            codec, state, name, percent, rate = m.groups()
            audio = codec == "none"
            try:
                speed = float(rate or 0)
            except ValueError:
                speed = 0
            try:
                fraction = float(percent.rstrip("%")) / 100
            except ValueError:
                fraction = 0
            if not math.isfinite(fraction):
                return
            transfer = None
            if state == "downloading" and math.isfinite(speed) and speed > 0:
                transfer = {"bps": round(speed), "at": time.time()}
            progress(
                (0 if audio else 0.12) + fraction * (0.12 if audio else 0.85), transfer=transfer
            )
            if (
                audio
                and state == "finished"
                and not ready.done()
                and re.fullmatch(r"video\.f[\w.-]+", name)
            ):
                # yt-dlp removes component files after merging. Pin just this inode.
                # Unsupported names/filesystems simply wait for the multiplexed file.
                early = folder / "early-audio"
                try:
                    early.hardlink_to(tmp / name)
                except OSError:
                    return
                ready.set_result(early)

    fmt = "ba[ext=m4a]+bv[height<=1080][vcodec^=avc1]/b[height<=1080][ext=mp4]/ba+bv[height<=1080]/b[height<=1080]/ba+bv/b"
    args = (
        sys.executable,
        "-u",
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
        "download:DL %(info.vcodec)s %(progress.status)s %(progress.filename)j "
        "%(progress._percent)s %(progress.speed)s",
        "--print",
        "before_dl:" + SOURCE_PRINT,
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
    )
    try:
        await run(tmp, *args, line=handle)
    finally:
        if poster:
            # Never delay a short download or let an optional thumbnail fail it.
            if not poster.done():
                poster.cancel()
            await asyncio.gather(poster, return_exceptions=True)
    source = tmp / "video.mkv"
    if not source.exists():
        raise ValueError("未获得视频，请确认链接可用且不是直播或预告。")
    info = await probe(source)
    source.replace(folder / "source.mkv")
    return info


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
    hw = (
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
    )
    quality = (
        "x264 高画质",
        ["-c:v", "libx264", "-crf", "19", "-preset", "superfast", "-pix_fmt", "yuv420p"],
    )
    # Retain subpixel refinement, 8x8 transforms and entropy coding. Unmodified
    # ultrafast needs substantially more space to preserve the same detail.
    fast = (
        "x264 快速",
        [
            "-c:v",
            "libx264",
            "-crf",
            "21",
            "-preset",
            "ultrafast",
            "-x264-params",
            "8x8dct=1:subme=1:me=dia:cabac=1:deblock=0,0",
            "-pix_fmt",
            "yuv420p",
        ],
    )
    # Jobs created before the profile selector used hardware by default.
    profile = job.get("encoding", "hardware")
    encoders = {"hardware": [hw, quality], "fast": [fast, quality], "quality": [quality]}[profile]
    if soft and info["video"] == "h264":
        encoders = [("直接封装", ["-c:v", "copy"])]
    for index, (name, opts) in enumerate(encoders):
        if index:
            progress(0)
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
            if index + 1 == len(encoders):
                raise
            update(note=f"{name} 编码失败，已切换到 {encoders[index + 1][0]}。")


async def prepare_source(folder, job, meter, ready):
    source = folder / "source.mkv"
    if not source.exists():
        with meter.stage("download") as progress:
            info = await download(folder, job, meter.update, progress, ready)
    else:
        info = await probe(source)
    if not ready.done():
        ready.set_result(source)
    seconds = info["duration"]
    meter.update(duration=seconds, resolution=f"{info['w']} × {info['h']}")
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
                source.name,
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
            pass  # Poster creation is optional.
    return info


async def extract(folder, path, meter):
    audio = folder / "speech.wav"
    if not audio.exists():
        duration = meter.job.get("duration")
        with meter.stage("extract") as progress:
            await run(
                folder,
                *FF,
                "-i",
                path.name,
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
                line=ff_progress(duration, progress) if duration else None,
            )
            (folder / "tmp.wav").replace(audio)
    with wave.open(str(audio), "rb") as wav:
        seconds = wav.getnframes() / wav.getframerate()
    if seconds <= 0:
        raise ValueError("音轨时长无效。")
    return audio, seconds


class IncompleteText(Exception):
    """Whisper can cut a multibyte token short at a decoding boundary."""


async def recognize(folder, job, meter, audio, seconds, batches):
    def batcher():
        sent = 0

        def publish(cues):
            nonlocal sent
            while batches is not None and len(cues) - sent >= BATCH_SIZE:
                group = cues[sent : sent + BATCH_SIZE]
                batches.put_nowait((sent, group, group[-1].end / (seconds * 1000)))
                sent += BATCH_SIZE

        return publish

    if job["model"] == "doubao-tos":
        with meter.stage("transcribe") as progress:
            return await recording.transcribe(audio, seconds, progress)
    if job["model"] == "doubao":
        with meter.stage("transcribe") as progress:
            cues = await doubao.transcribe(audio, progress, batcher())
            save(folder / "recognition.srt", srt(cues, "ja"))
            return cues

    model = MODELS[job["model"]]
    if not model.is_file():
        raise RuntimeError("缺少本地模型，请运行 ./setup.sh 后重试。")
    raw = folder / "whisper.srt"
    with meter.stage("transcribe") as progress:

        async def attempt(*options):
            partial = []
            publish = batcher()

            def asr(line):
                if m := re.search(r"progress =\s*(\d+)%", line):
                    progress(int(m[1]) / 100)
                if m := re.match(r"^\[([\d:.,]+ --> [\d:.,]+)\]\s*(.+)$", line):
                    if "\ufffd" in m[2]:
                        raise IncompleteText
                    if batches is not None:
                        append_cue(partial, m[1], m[2], seconds)
                        publish(partial)

            await run(
                folder,
                "whisper-cli",
                "-t",
                "4",
                "-bo",
                "1",
                "-bs",
                "1",
                *options,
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
            return parse_srt(raw.read_text(encoding="utf-8"), seconds)

        try:
            cues = await attempt("-nf")
        except (IncompleteText, UnicodeDecodeError):
            # Do not silently discard a partial Japanese token or send it to the API.
            meter.update(note="识别结果含残缺字符，已清除上下文并重新转写。")
            progress(0)
            try:
                cues = await attempt("-mc", "0")
            except (IncompleteText, UnicodeDecodeError) as exc:
                raise RuntimeError("重试后仍有残缺字符，请尝试其他转写模型。") from exc
        raw.replace(folder / "recognition.srt")
    return cues


async def prepare_text(folder, job, meter, ready, media, batches):
    path = await ready
    raw = folder / "recognition.srt"
    if raw.exists():
        cues = parse_srt(raw.read_text(), (await media)["duration"])
    else:
        try:
            audio, seconds = await extract(folder, path, meter)
        except (CommandError, wave.Error, ValueError, EOFError):
            if path.name != "early-audio":
                raise
            await media
            (folder / "speech.wav").unlink(missing_ok=True)
            audio, seconds = await extract(folder, folder / "source.mkv", meter)
        cues = await recognize(folder, job, meter, audio, seconds, batches)
        audio.unlink(missing_ok=True)
    save(folder / "audio.srt", srt(cues, "ja"))
    if batches is not None:
        # The definitive SRT may differ from the incremental stdout. Recheck
        # every batch by exact ordered text and IDs before using any translation.
        batches.put_nowait((None, cues, 1))
    return cues


async def translate_stream(folder, meter, batches):
    offset, group, fraction = await batches.get()
    with meter.stage("translate") as progress:
        async with translation_client() as client:
            while offset is not None:
                await translate(group, folder, lambda _: None, offset=offset, client=client)
                progress(fraction)
                offset, group, fraction = await batches.get()
            await translate(group, folder, progress, client=client)


async def prepare(folder, job, meter):
    await recording.cleanup(folder)
    ready = asyncio.get_running_loop().create_future()
    saved = folder / "lines.json"
    early = folder / "early-audio"
    early.unlink(missing_ok=True)
    if not saved.exists() and not (folder / "source.mkv").exists():
        # A previous, interrupted download might have selected a different track.
        # Never combine speculative recognition from that attempt with new media.
        for name in ("speech.wav", "recognition.srt", "audio.srt"):
            (folder / name).unlink(missing_ok=True)
    if saved.exists():
        ready.set_result(folder / "source.mkv")
        info = await prepare_source(folder, job, meter, ready)
        return info, [Cue(**row) for row in json.loads(saved.read_text())]

    if job["model"] in ("doubao", "doubao-tos") and not (folder / "recognition.srt").exists():
        doubao.require_key()
        if job["model"] == "doubao-tos":
            recording.settings()

    batches = asyncio.Queue() if job["language"] != "ja" else None
    media = asyncio.create_task(prepare_source(folder, job, meter, ready))
    text = asyncio.create_task(prepare_text(folder, job, meter, ready, media, batches))
    tasks = [media, text]
    try:
        if batches is not None:
            translator = asyncio.create_task(translate_stream(folder, meter, batches))
            tasks.append(translator)
        # Let a usable transcript finish even when the API is unavailable.
        info, cues = await asyncio.gather(media, text)
        if batches is not None:
            await translator
        save(saved, json.dumps([asdict(c) for c in cues], ensure_ascii=False))
        return info, cues
    finally:
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        early.unlink(missing_ok=True)


async def pipeline(folder, job, update):
    meter = Progress(job, update)
    info, cues = await prepare(folder, job, meter)
    lang = job["language"]
    with meter.stage("style"):
        save(folder / "audio.srt", srt(cues, "ja"))
        if lang != "ja":
            save(folder / "zh.srt", srt(cues, "zh"))
        ass, extra, pages = layout(cues, info["w"], info["h"], lang, job["size"], job["position"])
        save(folder / "audio.ass", ass)
        save(folder / "subtitles.srt", srt(pages, lang))
        if job["position"] == "soft":
            save(folder / "preview.vtt", vtt(pages, lang))
    with meter.stage("encode") as progress:
        await encode(folder, job, info, extra, update, progress)
