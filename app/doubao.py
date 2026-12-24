"""Doubao streaming ASR 2.0, Japanese sentence recognition over WebSocket v3."""

import asyncio
import gzip
import hashlib
import json
import struct
import wave
import zlib
from uuid import uuid4

import websockets
from websockets.exceptions import InvalidStatus, WebSocketException

from . import config
from .subtitles import Cue, clean
from .translate import save

URL = "wss://openspeech.bytedance.com/api/v3/sauc/bigmodel_nostream"
RESOURCE = "volc.seedasr.sauc.duration"
RATE = 16000
PACKET = RATE * 2 // 5  # 200 ms of mono signed 16-bit PCM, in bytes.
WINDOW = RATE * 120  # Limit the size of cumulative responses and the cost of a retry.
SETTINGS = {
    "audio": {
        "language": "ja-JP",
        "format": "pcm",
        "codec": "raw",
        "rate": RATE,
        "bits": 16,
        "channel": 1,
    },
    "request": {
        "model_name": "bigmodel",
        "show_utterances": True,
        "result_type": "full",
        "enable_itn": True,
        "enable_punc": True,
        "enable_ddc": False,
    },
}
INIT = json.dumps(SETTINGS).encode()


class DoubaoError(RuntimeError):
    """Only expose known, non-sensitive messages to the job log."""


def require_key():
    key = config.doubao_key()
    if not key:
        raise DoubaoError("请在项目 .env 中设置 DOUBAO_API_KEY，或选择本机 Whisper。")
    if not key.isascii() or not key.isprintable() or " " in key:
        raise DoubaoError("DOUBAO_API_KEY 格式无效，请复制豆包语音控制台的 API Key。")
    return key


def packet(seq, data, *, last=False):
    # Version 1, one header word. Positive sequence for every frame except the last.
    payload = gzip.compress(data, compresslevel=1)
    kind = 0x11 if seq == 1 else 0x23 if last else 0x21
    header = bytes((0x11, kind, 0x11 if seq == 1 else 0x01, 0))
    return header + struct.pack(">iI", -seq if last else seq, len(payload)) + payload


def response(frame):
    if not isinstance(frame, bytes) or len(frame) < 8 or frame[0] != 0x11:
        raise ValueError("Invalid ASR header")
    kind, flags = frame[1] >> 4, frame[1] & 15
    if kind == 0xF:
        code = struct.unpack_from(">I", frame, 4)[0]
        raise DoubaoError(f"豆包转写失败（错误码 {code}），请检查语音服务权限和用量。")
    if kind != 9 or frame[2] not in (0x10, 0x11):
        raise ValueError("Unexpected ASR response")
    offset = 4 + (4 if flags & 1 else 0) + (4 if flags & 4 else 0)
    size = struct.unpack_from(">I", frame, offset)[0]
    payload = frame[offset + 4 :]
    if len(payload) != size:
        raise ValueError("Truncated ASR response")
    data = json.loads(gzip.decompress(payload) if frame[2] & 1 else payload)
    if not isinstance(data, dict):
        raise ValueError("Invalid ASR payload")
    return data, bool(flags & 2)


async def send_audio(ws, pcm):
    for seq, start in enumerate(range(0, len(pcm), PACKET), 2):
        end = start + PACKET
        await ws.send(packet(seq, pcm[start:end], last=end >= len(pcm)))
        # Sending prerecorded audio may never block on a fast connection.
        await asyncio.sleep(0)


async def recognize_part(pcm, progress):
    headers = {
        "X-Api-Key": require_key(),
        "X-Api-Resource-Id": RESOURCE,
        "X-Api-Request-Id": str(uuid4()),
    }
    try:
        async with websockets.connect(
            URL, additional_headers=headers, compression=None, open_timeout=15, close_timeout=2
        ) as ws:
            await ws.send(packet(1, INIT))
            _, last = response(await asyncio.wait_for(ws.recv(), 20))
            if last:
                raise DoubaoError("豆包在接收音频前结束了识别。")
            sender = asyncio.create_task(send_audio(ws, pcm))
            try:
                while True:
                    data, last = response(await asyncio.wait_for(ws.recv(), 60))
                    duration = data.get("audio_info", {}).get("duration", 0)
                    if duration:
                        progress(min(len(pcm) // 2, round(duration * RATE / 1000)))
                    if last:
                        await sender
                        return final_rows(data, len(pcm) * 500 // RATE)
            finally:
                sender.cancel()
                await asyncio.gather(sender, return_exceptions=True)
    except InvalidStatus as exc:
        status = exc.response.status_code
        if status in (401, 403):
            raise DoubaoError(
                f"豆包拒绝访问（HTTP {status}）。请核对 DOUBAO_API_KEY 并在同一项目开通"
                "「流式语音识别 2.0」小时版。"
            ) from None
        raise DoubaoError(f"豆包连接失败（HTTP {status}），请检查服务状态和额度。") from None
    except TimeoutError:
        raise DoubaoError("等待豆包响应超时，请稍后重试。") from None
    except (WebSocketException, OSError) as exc:
        raise DoubaoError(f"豆包语音连接中断（{type(exc).__name__}），请检查网络后重试。") from None
    except (ValueError, TypeError, AttributeError, EOFError, struct.error, zlib.error):
        raise DoubaoError("豆包返回的数据格式无效，请检查语音服务。") from None


def final_rows(data, duration):
    """Read only the final cumulative result, never provisional or repeated text."""
    elapsed = data.get("audio_info", {}).get("duration")
    if elapsed is not None and elapsed + 250 < duration:
        raise DoubaoError("豆包未处理完整音轨，请重试。")
    result = data.get("result", {})
    rows = []
    for group in result if isinstance(result, list) else [result]:
        if group.get("text") and not group.get("utterances"):
            raise DoubaoError("豆包返回的文字缺少分句时间戳，无法生成字幕。")
        for item in group.get("utterances", []):
            text = clean(item.get("text", ""))
            if not text:
                continue
            start, end = item.get("start_time"), item.get("end_time")
            if type(start) is not int or type(end) is not int or end <= start:
                raise DoubaoError("豆包返回的分句时间戳无效。")
            start = max(start, rows[-1][1] if rows else 0)
            end = min(end, duration)
            if end - start >= 20:
                rows.append([start, end, text])
    return rows


def parts(wav):
    """Cut long tracks at a quiet point in the last 10 seconds of each window."""
    while wav.tell() < wav.getnframes():
        start = wav.tell()
        samples = wav.readframes(WINDOW)
        if not samples:
            raise DoubaoError("音频文件不完整。")
        if wav.tell() < wav.getnframes():
            tail = memoryview(samples).cast("h")[-RATE * 10 :]
            step = RATE // 5
            quiet = min(range(0, len(tail), step), key=lambda i: sum(map(abs, tail[i : i + step])))
            count = len(samples) // 2 - len(tail) + quiet + step // 2
            samples = samples[: count * 2]
            wav.setpos(start + count)
        yield start, samples


async def transcribe(audio, progress, on_batch):
    cues = []
    with wave.open(str(audio), "rb") as wav:
        total = wav.getnframes()
        if (wav.getframerate(), wav.getsampwidth(), wav.getnchannels()) != (RATE, 2, 1):
            raise DoubaoError("豆包需要 16 kHz 单声道 16 位音频。")
        for start, pcm in parts(wav):
            # A failed download may be retried with a different track. Match exact audio.
            digest = hashlib.sha256(INIT)
            digest.update(pcm)
            cache = audio.parent / f"doubao-{digest.hexdigest()}.json"
            if cache.exists():
                rows = json.loads(cache.read_text())
            else:
                rows = await recognize_part(pcm, lambda n, base=start: progress((base + n) / total))
                save(cache, json.dumps(rows, ensure_ascii=False))
            offset = start * 1000 // RATE
            cues.extend(Cue(a + offset, b + offset, text) for a, b, text in rows)
            progress(wav.tell() / total)
            on_batch(cues)
    if not cues:
        raise DoubaoError("豆包没有识别到有效日语语音，请检查音轨或切换模型。")
    return cues
