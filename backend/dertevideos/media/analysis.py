"""Media analysis built on FFmpeg filters (no ML models required):
silence detection, scene-change detection, thumbnails and proxies."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

_SIL_START = re.compile(r"silence_start:\s*(-?[\d.]+)")
_SIL_END = re.compile(r"silence_end:\s*(-?[\d.]+)")
_PTS = re.compile(r"pts_time:([\d.]+)")
_SCDET = re.compile(r"lavfi\.scd\.time:\s*([\d.]+)")


def _run(cmd: list[str], timeout: float = 1800) -> str:
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if p.returncode != 0:
        raise RuntimeError(p.stderr[-2000:])
    return p.stderr


def detect_silences(path: Path, *, noise_db: float = -35.0, min_dur: float = 0.45, ffmpeg_bin: str = "ffmpeg",
                    duration: float | None = None) -> list[tuple[float, float]]:
    err = _run([ffmpeg_bin, "-hide_banner", "-nostdin", "-i", str(path), "-vn", "-af",
                f"silencedetect=noise={noise_db}dB:d={min_dur}", "-f", "null", "-"])
    out: list[tuple[float, float]] = []
    start = None
    for line in err.splitlines():
        if m := _SIL_START.search(line):
            start = max(0.0, float(m.group(1)))
        elif (m := _SIL_END.search(line)) and start is not None:
            out.append((round(start, 3), round(float(m.group(1)), 3)))
            start = None
    if start is not None and duration:
        out.append((round(start, 3), round(duration, 3)))
    return out


def speech_segments(duration: float, silences: list[tuple[float, float]], *, pad: float = 0.12,
                    min_len: float = 0.4) -> list[tuple[float, float]]:
    """Complement of silences, padded so cuts don't clip word edges."""
    keep, t = [], 0.0
    for s, e in sorted(silences):
        if s - t > 0:
            keep.append((max(0.0, t - pad), min(duration, s + pad)))
        t = e
    if duration - t > 0:
        keep.append((max(0.0, t - pad), duration))
    merged: list[list[float]] = []
    for s, e in keep:
        if merged and s <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    return [(round(s, 3), round(e, 3)) for s, e in merged if e - s >= min_len]


def detect_scenes(path: Path, *, threshold: float = 10.0, ffmpeg_bin: str = "ffmpeg") -> list[float]:
    """Scene cut timestamps using FFmpeg's scdet (threshold in 0-100)."""
    err = _run([ffmpeg_bin, "-hide_banner", "-nostdin", "-i", str(path), "-an", "-vf",
                f"scale=320:-2,scdet=threshold={threshold}", "-f", "null", "-"])
    return sorted({round(float(m.group(1)), 3) for m in _SCDET.finditer(err)})


def shots_from_cuts(duration: float, cuts: list[float], min_len: float = 0.5) -> list[tuple[float, float]]:
    pts = [0.0] + [c for c in cuts if 0 < c < duration] + [duration]
    return [(round(a, 3), round(b, 3)) for a, b in zip(pts, pts[1:]) if b - a >= min_len]


def make_thumbnail(path: Path, out: Path, at: float, *, kind: str = "video", ffmpeg_bin: str = "ffmpeg") -> Path:
    seek = ["-ss", f"{max(0.0, at):.3f}"] if kind == "video" else []
    _run([ffmpeg_bin, "-hide_banner", "-nostdin", "-y", *seek, "-i", str(path), "-frames:v", "1",
          "-vf", "scale=480:480:force_original_aspect_ratio=decrease", "-q:v", "4", str(out)], timeout=120)
    return out


def make_proxy(path: Path, out: Path, *, ffmpeg_bin: str = "ffmpeg") -> Path:
    """540p-short-side H.264 proxy for fast preview/scrubbing in the browser."""
    _run([ffmpeg_bin, "-hide_banner", "-nostdin", "-y", "-i", str(path),
          "-vf", "scale='if(gt(iw,ih),-2,540)':'if(gt(iw,ih),540,-2)'", "-c:v", "libx264", "-preset", "veryfast",
          "-crf", "28", "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", str(out)])
    return out
