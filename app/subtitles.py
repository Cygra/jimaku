"""SRT times are integer milliseconds. Split long bilingual cues on a shared clock."""

import math
import re
from dataclasses import dataclass
from html import escape
from unicodedata import east_asian_width


@dataclass
class Cue:
    start: int
    end: int
    ja: str
    zh: str = ""


def clean(text):
    return " ".join(text.replace("\x00", "").split())


def stamp(t, ass=False):
    unit = 100 if ass else 1000
    seconds, fraction = divmod(t // 10 if ass else t, unit)
    h, minutes = divmod(seconds // 60, 60)
    if ass:
        return f"{h}:{minutes:02}:{seconds % 60:02}.{fraction:02}"
    return f"{h:02}:{minutes:02}:{seconds % 60:02},{fraction:03}"


def append_cue(result, timing, text, duration):
    """Apply the same timestamp and echo handling to live and finalized segments."""

    def ms(h, m, s, f):
        return ((int(h) * 60 + int(m)) * 60 + int(s)) * 1000 + int(f)

    times = re.findall(r"(\d+):(\d+):(\d+)[,.](\d{3})", timing)
    if len(times) != 2:
        return
    a, b = (ms(*t) for t in times)
    a = max(a, result[-1].end if result else 0)
    b = min(b, round(duration * 1000))
    ja = clean(text)
    # Sometimes the decoder emits an impossibly short echo at a window boundary.
    if (
        result
        and 0 < b - a < 400
        and a - result[-1].end < 300
        and len(ja) >= 5
        and result[-1].ja.endswith(ja)
    ):
        result[-1].end = b
    elif b - a >= 20 and ja:
        result.append(Cue(a, b, ja))


def parse_srt(text, duration):
    result = []
    for block in re.split(r"\n\s*\n", text.replace("\r", "").strip()):
        lines = block.splitlines()
        if len(lines) >= 3:
            append_cue(result, lines[1], " ".join(lines[2:]), duration)
    if not result:
        raise ValueError("没有识别到有效日语语音，请检查音轨或换一段视频。")
    return result


def srt(cues, language):
    blocks = []
    for c in cues:
        text = {"ja": c.ja, "zh": c.zh, "dual": c.zh + "\n" + c.ja}[language].strip()
        if text:
            blocks.append(f"{len(blocks) + 1}\n{stamp(c.start)} --> {stamp(c.end)}\n{text}\n")
    return "\n".join(blocks)


def vtt(cues, language):
    # Do not turn speaker text containing angle brackets into WebVTT markup.
    sections = srt(cues, language).strip().split("\n\n")
    out = ["WEBVTT"]
    for section in sections:
        _, timing, *text = section.splitlines()
        out.append(timing.replace(",", ".") + "\n" + escape("\n".join(text), quote=False))
    return "\n\n".join(out) + "\n"


def units(text):
    return sum(
        1 if east_asian_width(ch) in "WAF" else 0.62 if ch.isascii() and ch.islower() else 0.9
        for ch in text
    )


_TOKEN = re.compile(
    r"[A-Za-zＡ-Ｚａ-ｚ\d]+(?:[,.，．]\d+)*(?:(?<=\d)(?:日元|日圆|円))?|[ァ-ヺー・]+"
)


def split_text(text, n):
    """Prefer a punctuation or whitespace boundary close to the target."""
    parts = []
    for count in range(n, 1, -1):
        target = len(text) / count
        if target < 1:
            parts.append(text)
            text = ""
            continue

        # A comma inside a price must not be treated as a sentence boundary.
        # Prefer keeping names intact too, while still allowing long tokens to wrap.
        inside = {i for m in _TOKEN.finditer(text) for i in range(m.start() + 1, m.end())}

        def cost(i, target=target, text=text, inside=inside):
            return (
                abs(target - i)
                + 20 * (i in inside)
                - 3 * (text[i - 1] in "、。，！？,.?! ")
                + 4 * (text[i] in "、。，！？,.?!」）")
                + 2 * (text[i - 1] in "「（")
            )

        k = min(
            range(
                max(1, int(target * 0.76)),
                min(len(text) - count + 1, math.ceil(target * 1.2)) + 1,
            ),
            key=cost,
        )
        parts.append(text[:k].strip())
        text = text[k:].strip()
    return parts + [text]


# The style preview in static/studio.css uses the same scale factors.
SIZE_SCALE = {"small": 0.66, "normal": 0.77, "large": 0.90, "xl": 1.05}


def layout(cues, w, h, lang, size, position):
    # Explicit middle anchors, so the height of either script never moves the other.
    main = max(10, round(min(w / (17 if h > w else 28), h / 15.5) * SIZE_SCALE[size]))
    sub = round(main * 0.74) if lang == "dual" else main
    box = math.ceil((main * 1.7 + (sub * 1.17 if lang == "dual" else 0)) / 2) * 2
    extra = box if position == "band" else 0
    middle = (
        h + box / 2
        if extra
        else (box / 2 + h * 0.035 if position == "top" else h - box / 2 - h * 0.035)
    )
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h + extra}
WrapStyle: 2
ScaledBorderAndShadow: yes
YCbCr Matrix: TV.709

[V4+ Styles]
Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding
"""
    for style, font, sz, color in [
        ("ZH", "Hiragino Sans GB", main, "&H00FFFFFF"),
        ("JA", "Hiragino Sans", sub, "&H00E7DFD5" if lang == "dual" else "&H00FFFFFF"),
    ]:
        outline = max(1, round(sz * (0.025 if extra else 0.065), 1))
        shadow = 0 if extra else max(1, round(sz * 0.035))
        bold = 0 if style == "JA" and lang == "dual" else -1
        header += f"Style: {style},{font},{sz},{color},&H00FFFFFF,&H000F0C0A,&H80000000,{bold},0,0,0,100,100,0,0,1,{outline},{shadow},5,0,0,0,1\n"
    events = [
        header
        + "\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"
    ]
    pages = []
    for c in cues:
        ja, zh = ("" if lang == "zh" else c.ja), ("" if lang == "ja" else c.zh)
        n = max(1, math.ceil(max(units(ja) * sub, units(zh) * main) / (w * 0.88)))
        n = min(n, max(1, (c.end - c.start) // 400))
        for i, (jp, cn) in enumerate(zip(split_text(ja, n), split_text(zh, n), strict=False)):
            a, b = (c.start + (c.end - c.start) * j // n for j in (i, i + 1))
            if not (jp or cn):
                continue
            pages.append(Cue(a, b, jp, cn))
            for name, line, sz, dy in [
                ("ZH", cn, main, -sub * 0.56),
                ("JA", jp, sub, main * 0.56),
            ]:
                if not line:
                    continue
                y = round(middle + (dy if jp and cn else 0))
                line = line.translate(str.maketrans({"{": "｛", "}": "｝", "\\": "＼"}))
                fs = min(sz, max(1, int(0.91 * w / units(line))))
                tag = f"{{\\pos({w // 2},{y})\\fs{fs}}}"
                events.append(
                    f"Dialogue: 0,{stamp(a, True)},{stamp(b, True)},{name},,0,0,0,,{tag}{line}"
                )
    return "\n".join(events) + "\n", extra, pages
