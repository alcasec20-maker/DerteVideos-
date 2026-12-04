"""Automatic quality control of a rendered file.

One decode pass collects: black frames, frozen frames, EBU R128 loudness and
true peak. Combined with ffprobe metadata and the expected render settings it
yields a list of findings and a 0-100 score. Nothing is hidden: every check
reports what it measured.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

from .probe import probe

_BLACK = re.compile(r"black_start:([\d.]+)\s+black_end:([\d.]+)\s+black_duration:([\d.]+)")
_FREEZE_S = re.compile(r"freeze_start:\s*([\d.]+)")
_FREEZE_D = re.compile(r"freeze_duration:\s*([\d.]+)")
_I = re.compile(r"^\s*I:\s*(-?[\d.]+|-inf)\s*LUFS", re.M)
_TP = re.compile(r"^\s*Peak:\s*(-?[\d.]+|-inf)\s*dBFS", re.M)

PLATFORM_LIMITS = {
    # Max duration in seconds. Platform limits change: verify against official
    # docs before each release (see API_INTEGRATIONS.md, "Límites de plataforma").
    "tiktok": 600, "youtube_shorts": 180, "instagram_reels": 180, "youtube": 43200,
}


def run_qc(path: Path, expected: dict, *, ffmpeg_bin: str = "ffmpeg", ffprobe_bin: str = "ffprobe",
           platform: str | None = None) -> dict:
    info = probe(path, ffprobe_bin)
    findings: list[dict] = []
    score = 100

    def add(level: str, code: str, msg: str, penalty: int):
        nonlocal score
        findings.append({"level": level, "code": code, "message": msg})
        score -= penalty

    if (info.width, info.height) != (expected["width"], expected["height"]):
        add("error", "resolution", f"Resolución {info.width}x{info.height}, se esperaba {expected['width']}x{expected['height']}", 30)
    if info.fps and abs(info.fps - expected["fps"]) > 0.05:
        add("error", "fps", f"FPS {info.fps}, se esperaba {expected['fps']}", 15)
    if info.duration_s is None or abs(info.duration_s - expected["duration"]) > max(0.25, 1.5 / expected["fps"] * 3):
        add("warning", "duration", f"Duración {info.duration_s}s, se esperaba {expected['duration']}s", 10)
    if not info.has_audio:
        add("error", "audio_missing", "El archivo no tiene pista de audio", 20)

    p = subprocess.run(
        [ffmpeg_bin, "-hide_banner", "-nostdin", "-i", str(path),
         "-vf", "blackdetect=d=0.4:pix_th=0.08,freezedetect=n=-60dB:d=2",
         "-af", "ebur128=peak=true", "-f", "null", "-"],
        capture_output=True, text=True, timeout=3600)
    err = p.stderr
    if p.returncode != 0:
        add("error", "decode", "El archivo no se pudo decodificar completo (posible corrupción)", 40)

    blacks = [{"start": float(a), "end": float(b), "duration": float(c)} for a, b, c in _BLACK.findall(err)]
    for b in blacks:
        add("warning", "black_frames", f"Fotogramas negros {b['start']:.2f}s–{b['end']:.2f}s", 5)
    freezes = [float(x) for x in _FREEZE_S.findall(err)]
    fdur = [float(x) for x in _FREEZE_D.findall(err)]
    for s, d in zip(freezes, fdur + [None] * (len(freezes) - len(fdur))):
        add("warning", "frozen_frames", f"Imagen congelada desde {s:.2f}s" + (f" durante {d:.2f}s" if d else ""), 4)

    summary = err[err.rfind("Summary:"):] if "Summary:" in err else ""
    lufs = tp = None
    if m := _I.search(summary):
        lufs = None if m.group(1) == "-inf" else float(m.group(1))
    if m := _TP.search(summary):
        tp = None if m.group(1) == "-inf" else float(m.group(1))
    if info.has_audio:
        if lufs is None:
            add("warning", "silent_audio", "El audio es silencio absoluto", 5)
        elif not -16.5 <= lufs <= -11.5:
            add("warning", "loudness", f"Sonoridad integrada {lufs} LUFS (objetivo −14 ±2)", 5)
        if tp is not None and tp > -0.5:
            add("error", "clipping", f"True peak {tp} dBTP: riesgo de saturación", 10)

    if platform and platform in PLATFORM_LIMITS and info.duration_s and info.duration_s > PLATFORM_LIMITS[platform]:
        add("error", "platform_duration", f"Supera la duración máxima configurada para {platform}", 20)

    return {
        "score": max(0, score),
        "passed": not any(f["level"] == "error" for f in findings),
        "measured": {
            "width": info.width, "height": info.height, "fps": info.fps, "duration_s": info.duration_s,
            "video_codec": info.video_codec, "audio_codec": info.audio_codec, "bit_rate": info.bit_rate,
            "integrated_lufs": lufs, "true_peak_dbtp": tp, "black_segments": blacks, "freeze_starts": freezes,
        },
        "findings": findings,
        "not_checked": ["precisión de subtítulos (requiere ASR, Fase 2)", "marcas de agua (requiere visión, Fase 2)",
                        "metraje repetido (requiere embeddings, Fase 2)"],
    }
