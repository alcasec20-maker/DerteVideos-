"""Subtitle generation: ASS (burned-in, styled, safe-area aware) and SRT export."""
from __future__ import annotations

import re

from ..timeline import Cue, SubtitleStyle

# Fraction of frame height kept clear at the bottom for platform UI
# (captions, buttons). Vertical platforms overlay much more UI.
SAFE_BOTTOM = {"9:16": 0.20, "4:5": 0.12, "1:1": 0.09, "16:9": 0.08}
SAFE_TOP = {"9:16": 0.14, "4:5": 0.08, "1:1": 0.07, "16:9": 0.07}


def _ass_color(hex_color: str, alpha: int = 0) -> str:
    h = hex_color.lstrip("#")
    if len(h) != 6 or not re.fullmatch(r"[0-9A-Fa-f]{6}", h):
        h = "FFFFFF"
    r, g, b = h[0:2], h[2:4], h[4:6]
    return f"&H{alpha:02X}{b}{g}{r}".upper()


def _ass_time(t: float) -> str:
    t = max(0.0, t)
    cs = int(round(t * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _srt_time(t: float) -> str:
    ms = int(round(max(0.0, t) * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _ass_text(text: str, uppercase: bool) -> str:
    text = text.replace("\\", "⧵").replace("{", "(").replace("}", ")")
    if uppercase:
        text = text.upper()
    return text.replace("\r", "").replace("\n", "\\N")


def build_ass(cues: list[Cue], style: SubtitleStyle, width: int, height: int, aspect: str, font_override: str | None = None) -> str:
    short = min(width, height)
    size = max(16, int(short * style.size_ratio))
    margin_lr = int(width * 0.07)
    if style.position == "bottom":
        align, margin_v = 2, int(height * SAFE_BOTTOM.get(aspect, 0.08))
    elif style.position == "top":
        align, margin_v = 8, int(height * SAFE_TOP.get(aspect, 0.07))
    else:
        align, margin_v = 5, 0
    border_style = 3 if style.box else 1
    back = _ass_color("#000000", 0x60) if style.box else _ass_color("#000000", 0x80)
    font = font_override or style.font
    header = (
        "[Script Info]\nScriptType: v4.00+\nWrapStyle: 0\nScaledBorderAndShadow: yes\n"
        f"PlayResX: {width}\nPlayResY: {height}\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
        "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Default,{font},{size},{_ass_color(style.primary_color)},{_ass_color(style.primary_color)},"
        f"{_ass_color(style.outline_color)},{back},-1,0,0,0,100,100,0,0,{border_style},"
        f"{style.outline * short / 1080:.1f},{1.0 * short / 1080:.1f},{align},{margin_lr},{margin_lr},{margin_v},1\n\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )
    lines = [
        f"Dialogue: 0,{_ass_time(c.start)},{_ass_time(c.end)},Default,,0,0,0,,{_ass_text(c.text, style.uppercase)}"
        for c in sorted(cues, key=lambda c: c.start)
    ]
    return header + "\n".join(lines) + "\n"


def build_srt(cues: list[Cue]) -> str:
    out = []
    for i, c in enumerate(sorted(cues, key=lambda c: c.start), 1):
        out.append(f"{i}\n{_srt_time(c.start)} --> {_srt_time(c.end)}\n{c.text.strip()}\n")
    return "\n".join(out)


def cues_from_script(script: str, start: float, end: float, max_words: int = 6) -> list[Cue]:
    """Split a narration script into short caption chunks distributed over
    [start, end] proportionally to character count. Used when no word-level
    timestamps exist (no ASR in Phase 1). Timing is approximate by design."""
    words = script.split()
    if not words or end <= start:
        return []
    chunks: list[str] = []
    cur: list[str] = []
    for w in words:
        cur.append(w)
        if len(cur) >= max_words or re.search(r"[.!?;:,]$", w) and len(cur) >= 3:
            chunks.append(" ".join(cur)); cur = []
    if cur:
        chunks.append(" ".join(cur))
    total_chars = sum(len(c) + 1 for c in chunks)
    span, t, cues = end - start, start, []
    for ch in chunks:
        d = span * (len(ch) + 1) / total_chars
        cues.append(Cue(start=round(t, 3), end=round(t + d, 3), text=ch))
        t += d
    return cues
