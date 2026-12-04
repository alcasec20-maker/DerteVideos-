"""ffprobe wrapper and honest quality classification."""
from __future__ import annotations

import json
import subprocess
from dataclasses import asdict, dataclass
from fractions import Fraction
from pathlib import Path

IMAGE_CODECS = {"png", "mjpeg", "webp", "bmp", "tiff", "gif", "jpegls"}


class ProbeError(Exception):
    pass


@dataclass
class MediaInfo:
    kind: str  # video | audio | image | other
    duration_s: float | None
    width: int | None
    height: int | None
    fps: float | None
    has_audio: bool
    video_codec: str | None
    audio_codec: str | None
    format_name: str
    bit_rate: int | None
    sample_rate: int | None
    raw: dict

    def to_dict(self) -> dict:
        d = asdict(self)
        d.pop("raw")
        return d


def _fps(rate: str | None) -> float | None:
    if not rate or rate in {"0/0", "0"}:
        return None
    try:
        v = float(Fraction(rate))
    except (ValueError, ZeroDivisionError):
        return None
    return round(v, 3) if 0 < v < 1000 else None


def probe(path: Path, ffprobe_bin: str = "ffprobe") -> MediaInfo:
    cmd = [ffprobe_bin, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=120, check=True).stdout
    except subprocess.CalledProcessError as e:
        raise ProbeError(e.stderr.strip() or "ffprobe failed") from e
    except subprocess.TimeoutExpired as e:
        raise ProbeError("ffprobe timed out") from e
    data = json.loads(out or "{}")
    streams = data.get("streams", [])
    fmt = data.get("format", {})
    v = next((s for s in streams if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")), None)
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    dur = fmt.get("duration") or (v or a or {}).get("duration")
    duration = float(dur) if dur not in (None, "N/A") else None

    if v is not None:
        is_image = v.get("codec_name") in IMAGE_CODECS and (duration is None or duration < 0.05 or
                                                            int(v.get("nb_frames", "0") or 0) <= 1)
        kind = "image" if is_image else "video"
    elif a is not None:
        kind = "audio"
    else:
        kind = "other"
    br = fmt.get("bit_rate")
    return MediaInfo(
        kind=kind,
        duration_s=None if kind == "image" else duration,
        width=int(v["width"]) if v and v.get("width") else None,
        height=int(v["height"]) if v and v.get("height") else None,
        fps=None if kind != "video" else (_fps(v.get("avg_frame_rate")) or _fps(v.get("r_frame_rate"))),
        has_audio=a is not None,
        video_codec=v.get("codec_name") if v else None,
        audio_codec=a.get("codec_name") if a else None,
        format_name=fmt.get("format_name", ""),
        bit_rate=int(br) if br and br != "N/A" else None,
        sample_rate=int(a["sample_rate"]) if a and a.get("sample_rate") else None,
        raw=data,
    )


def quality_class(width: int | None, height: int | None) -> str | None:
    """Classify by the *short* side so vertical and landscape are treated alike."""
    if not width or not height:
        return None
    short = min(width, height)
    if short >= 2160:
        return "native_4k"
    if short >= 1440:
        return "1440p"
    if short >= 1080:
        return "1080p"
    if short >= 720:
        return "720p"
    return "sd"


QUALITY_RANK = {"sd": 0, "720p": 1, "1080p": 2, "1440p": 3, "native_4k": 4}
