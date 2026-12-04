"""FFmpeg renderer: Timeline -> MP4.

Builds a single filter graph per render:
  main track clips -> scale/crop|pad -> fps -> concat (video + audio)
  audio tracks     -> positioned with adelay -> speech bus / music bus
  music bus is ducked under speech with sidechaincompress
  master           -> loudnorm (-14 LUFS integrated, -1.5 dBTP)
  subtitles        -> libass burn-in (safe-area aware ASS)
Encoder: libx264 (CPU) by default; h264_nvenc when DV_RENDER_ENCODER=nvenc and a
GPU worker is available.
"""
from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from ..timeline import Timeline
from .probe import QUALITY_RANK, quality_class
from .subtitles import build_ass, build_srt

CRF_BY_QUALITY = {"economy": 24, "balanced": 21, "professional": 18, "maximum": 16}


class RenderError(Exception):
    pass


@dataclass
class AssetRef:
    id: str
    path: Path
    kind: str  # video | image | audio
    has_audio: bool
    width: int | None = None
    height: int | None = None
    duration_s: float | None = None


@dataclass
class RenderPlan:
    args: list[str]
    duration: float
    width: int
    height: int
    fps: int
    quality_report: dict
    files: dict[str, str] = field(default_factory=dict)  # name -> content written to workdir


def _hex(color: str) -> str:
    c = color.lstrip("#")
    return "0x" + (c if re.fullmatch(r"[0-9A-Fa-f]{6}", c) else "000000")


def build_render_plan(tl: Timeline, assets: dict[str, AssetRef], out_name: str, *, resolution: str | None = None,
                      quality_mode: str = "balanced", encoder: str = "x264", subtitle_font: str | None = None) -> RenderPlan:
    layout = tl.main_layout()
    if not layout:
        raise RenderError("la pista principal V1 está vacía: añade al menos un clip")
    W, H = tl.settings.size(resolution)
    fps = tl.settings.fps
    total = round(sum(c.duration for _, c in layout), 3)
    bg = _hex(tl.settings.background)

    args: list[str] = ["-hide_banner", "-y", "-nostdin"]
    filters: list[str] = []
    idx = 0
    vlabels, alabels = [], []
    source_classes: list[dict] = []

    def add_input(*inp: str) -> int:
        nonlocal idx
        args.extend(inp)
        idx += 1
        return idx - 1

    for n, (_, clip) in enumerate(layout):
        a = assets.get(clip.asset_id)
        if a is None:
            raise RenderError(f"falta el asset {clip.asset_id}")
        d = clip.duration
        if a.kind == "video":
            if a.duration_s and clip.out_s > a.duration_s + 0.05:
                raise RenderError(f"el clip {clip.id} supera la duración del asset ({a.duration_s:.2f}s)")
            vi = add_input("-ss", f"{clip.in_s:.3f}", "-t", f"{d:.3f}", "-i", str(a.path))
        elif a.kind == "image":
            vi = add_input("-loop", "1", "-framerate", str(fps), "-t", f"{d:.3f}", "-i", str(a.path))
        else:
            raise RenderError(f"el asset {a.id} ({a.kind}) no puede ir en la pista de vídeo")
        if clip.fit == "cover":
            geom = f"scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos,crop={W}:{H}"
        else:
            geom = (f"scale={W}:{H}:force_original_aspect_ratio=decrease:flags=lanczos,"
                    f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color={bg}")
        hidden = tl.main.hidden
        vchain = f"[{vi}:v]{geom},setsar=1,fps={fps},format=yuv420p,trim=duration={d:.3f},setpts=PTS-STARTPTS"
        if hidden:
            vchain += ",drawbox=c=black:t=fill"
        filters.append(vchain + f"[v{n}]")
        vlabels.append(f"[v{n}]")

        if a.kind == "video" and a.has_audio and not tl.main.muted and clip.volume > 0:
            filters.append(f"[{vi}:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,"
                           f"volume={clip.volume:.3f},atrim=duration={d:.3f},apad=whole_dur={d:.3f},asetpts=PTS-STARTPTS[a{n}]")
        else:
            si = add_input("-f", "lavfi", "-t", f"{d:.3f}", "-i", "anullsrc=r=48000:cl=stereo")
            filters.append(f"[{si}:a]aformat=sample_fmts=fltp:channel_layouts=stereo,asetpts=PTS-STARTPTS[a{n}]")
        alabels.append(f"[a{n}]")
        source_classes.append({"clip_id": clip.id, "asset_id": a.id, "width": a.width, "height": a.height,
                               "class": quality_class(a.width, a.height)})

    concat_in = "".join(f"{v}{a}" for v, a in zip(vlabels, alabels))
    filters.append(f"{concat_in}concat=n={len(layout)}:v=1:a=1[vcat][acat]")

    # ---- audio tracks ----
    speech, music = ["[acat]"], []
    for tr in tl.tracks:
        if tr.kind != "audio" or tr.muted:
            continue
        for k, clip in enumerate(tr.clips):
            if clip.start >= total or clip.volume == 0:
                continue
            a = assets.get(clip.asset_id)
            if a is None:
                raise RenderError(f"falta el asset {clip.asset_id}")
            if not a.has_audio:
                continue
            d = min(clip.duration, total - clip.start)
            ai = add_input("-ss", f"{clip.in_s:.3f}", "-t", f"{d:.3f}", "-i", str(a.path))
            lab = f"[t{tr.id}_{k}]"
            delay = int(round(clip.start * 1000))
            filters.append(f"[{ai}:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,"
                           f"volume={clip.volume:.3f},asetpts=PTS-STARTPTS,adelay={delay}:all=1{lab}")
            (music if tr.role == "music" else speech).append(lab)

    if len(speech) > 1:
        filters.append(f"{''.join(speech)}amix=inputs={len(speech)}:duration=first:normalize=0:dropout_transition=0[speech]")
    else:
        filters.append("[acat]anull[speech]")
    if music:
        if len(music) > 1:
            filters.append(f"{''.join(music)}amix=inputs={len(music)}:duration=longest:normalize=0[musicraw]")
        else:
            filters.append(f"{music[0]}anull[musicraw]")
        filters.append(f"[musicraw]apad,atrim=duration={total:.3f}[musicpad]")
        filters.append("[speech]asplit=2[sp_main][sp_key]")
        filters.append("[musicpad][sp_key]sidechaincompress=threshold=0.02:ratio=8:attack=15:release=350:makeup=1[ducked]")
        filters.append("[sp_main][ducked]amix=inputs=2:duration=first:normalize=0[premaster]")
    else:
        filters.append("[speech]anull[premaster]")
    filters.append(f"[premaster]loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000,atrim=duration={total:.3f}[aout]")

    files: dict[str, str] = {}
    vout = "[vcat]"
    if tl.cues and tl.subtitle_style.enabled:
        files["subs.ass"] = build_ass(tl.cues, tl.subtitle_style, W, H, tl.settings.aspect, subtitle_font)
        files["subs.srt"] = build_srt(tl.cues)
        filters.append("[vcat]ass=subs.ass[vsub]")
        vout = "[vsub]"

    args += ["-filter_complex", ";".join(filters), "-map", vout, "-map", "[aout]"]
    crf = CRF_BY_QUALITY.get(quality_mode, 21)
    preset = os.environ.get("DV_FFMPEG_PRESET", "veryfast")
    if encoder == "nvenc":
        args += ["-c:v", "h264_nvenc", "-preset", "p5", "-cq", str(crf), "-b:v", "0"]
    else:
        args += ["-c:v", "libx264", "-preset", preset, "-crf", str(crf), "-profile:v", "high"]
    args += ["-pix_fmt", "yuv420p", "-r", str(fps), "-g", str(fps * 2),
             "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
             "-movflags", "+faststart", "-t", f"{total:.3f}",
             "-progress", "pipe:1", "-nostats", out_name]

    out_rank_class = quality_class(W, H)
    ranks = [QUALITY_RANK[s["class"]] for s in source_classes if s["class"]]
    min_rank = min(ranks) if ranks else None
    inv = {v: k for k, v in QUALITY_RANK.items()}
    upscaled = [s for s in source_classes if s["class"] and QUALITY_RANK[s["class"]] < QUALITY_RANK[out_rank_class]]
    report = {
        "output": {"width": W, "height": H, "fps": fps, "class": out_rank_class, "codec": "h264", "crf": crf},
        "sources": source_classes,
        "lowest_source_class": inv.get(min_rank) if min_rank is not None else None,
        "native": not upscaled,
        "upscaled_clips": [s["clip_id"] for s in upscaled],
        "upscale_method": "lanczos (convencional, no IA)" if upscaled else None,
        "label": (f"{out_rank_class} nativo" if not upscaled
                  else f"Salida {out_rank_class} con {len(upscaled)} clip(s) reescalados desde {inv.get(min_rank)} — NO es {out_rank_class} nativo"),
    }
    return RenderPlan(args=args, duration=total, width=W, height=H, fps=fps, quality_report=report, files=files)


def run_render(plan: RenderPlan, workdir: Path, ffmpeg_bin: str = "ffmpeg",
               on_progress: Callable[[float], None] | None = None, timeout: float | None = None) -> Path:
    workdir.mkdir(parents=True, exist_ok=True)
    for name, content in plan.files.items():
        (workdir / name).write_text(content, encoding="utf-8")
    out = workdir / plan.args[-1]
    proc = subprocess.Popen([ffmpeg_bin, *plan.args], cwd=workdir, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, bufsize=1)
    stderr_tail: list[str] = []
    import threading

    def _drain():
        assert proc.stderr
        for line in proc.stderr:
            stderr_tail.append(line)
            if len(stderr_tail) > 60:
                stderr_tail.pop(0)

    t = threading.Thread(target=_drain, daemon=True)
    t.start()
    try:
        assert proc.stdout
        for line in proc.stdout:
            if line.startswith("out_time_us=") and on_progress and plan.duration > 0:
                try:
                    us = int(line.split("=", 1)[1])
                    on_progress(min(0.999, us / 1e6 / plan.duration))
                except ValueError:
                    pass
        rc = proc.wait(timeout=timeout)
    except BaseException:
        proc.kill()
        proc.wait()
        raise
    t.join(timeout=5)
    if rc != 0 or not out.exists() or out.stat().st_size == 0:
        raise RenderError("FFmpeg falló:\n" + "".join(stderr_tail[-25:]))
    return out
