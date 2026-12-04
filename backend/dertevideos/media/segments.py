"""Segment-based cinematic renderer.

render_scene():  one scene -> one high-quality intermediate segment (cached by
                 content hash). Shots get digital camera moves (push/pull/pan/
                 drift on stills via zoompan; drift on video via animated crop),
                 speed changes, word-synced cut points, scene grade (LUT),
                 vignette/grain, animated lower-third text and ambient audio.
assemble():      segments -> final master. Scene transitions (cut/dissolve/
                 fade-to-black) via xfade; narration placed per scene with J-cut
                 lead; music bed with crossfades ducked under narration;
                 SFX; voice EQ/compression; loudness normalised to -14 LUFS;
                 SRT/VTT from real word timings (optionally burned in).
Fixing one scene only re-renders that segment and re-runs assemble().
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from .grade import finishing_filters, write_cube
from .locks import ffmpeg_threads
from .music import bed_filter

LEAD_IN = 0.5      # visual time before narration starts in a scene
TAIL = 0.9         # visual time after narration ends


class SegmentError(Exception):
    pass


def _run(args: list[str], cwd: Path, timeout: float = 7200) -> None:
    p = subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    if p.returncode != 0:
        raise SegmentError(p.stderr[-2500:])


def content_hash(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()[:20]


def snap_cuts(weights: list[float], seg_dur: float, words: list[dict] | None, offset: float, window: float = 0.7,
              min_shot: float = 1.2) -> list[float]:
    """Shot durations proportional to weights, with each internal cut moved to the
    nearest pause between narrated words (within ±window) so cuts land on breaths."""
    total_w = sum(weights) or 1.0
    cuts, acc = [], 0.0
    for wt in weights[:-1]:
        acc += seg_dur * wt / total_w
        cuts.append(acc)
    if words:
        gaps = [offset + (a["end"] + b["start"]) / 2 for a, b in zip(words, words[1:]) if b["start"] - a["end"] >= 0.08]
        gaps += [offset + w["end"] for w in words if w["w"][-1:] in ".,;:!?…"]
        snapped = []
        for c in cuts:
            near = [g for g in gaps if abs(g - c) <= window]
            snapped.append(min(near, key=lambda g: abs(g - c)) if near else c)
        cuts = snapped
    pts = [0.0] + sorted(cuts) + [seg_dur]
    durs = [b - a for a, b in zip(pts, pts[1:])]
    # enforce minimum shot length by merging
    fixed = []
    for d in durs:
        if fixed and d < min_shot:
            fixed[-1] += d
        else:
            fixed.append(d)
    if len(fixed) > 1 and fixed[0] < min_shot:
        fixed[1] += fixed.pop(0)
    return [round(d, 3) for d in fixed]


@dataclass
class Shot:
    type: str                 # video | image | motion
    path: str
    camera: str = "drift"     # push_in | pull_out | pan_left | pan_right | tilt_up | drift | static
    in_s: float = 0.0
    src_duration: float | None = None
    speed: float = 1.0
    has_audio: bool = False
    width: int | None = None
    height: int | None = None
    overlay_text: str = ""
    weight: float = 1.0
    label: str = ""


@dataclass
class ScenePlan:
    index: int
    shots: list[Shot]
    narration_path: str | None
    narration_duration: float
    words: list[dict] | None = None
    grade: str = "neutral"
    fade_in_black: bool = False
    fade_out_black: bool = False
    min_duration: float = 3.0
    extra: dict = field(default_factory=dict)

    @property
    def duration(self) -> float:
        return round(max(self.min_duration, LEAD_IN + self.narration_duration + TAIL), 3)


def _zoompan(camera: str, n: int, W: int, H: int, fps: int) -> str:
    N = max(1, n - 1)
    e = f"(on/{N})"
    ez = f"({e}*{e}*(3-2*{e}))"   # smoothstep easing
    z, x, y = "1.06", "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"
    if camera == "push_in":
        z = f"1.0+0.14*{ez}"
    elif camera == "pull_out":
        z = f"1.14-0.14*{ez}"
    elif camera == "pan_left":
        z, x = "1.12", f"(iw-iw/zoom)*(1-{ez})"
    elif camera == "pan_right":
        z, x = "1.12", f"(iw-iw/zoom)*{ez}"
    elif camera == "tilt_up":
        z, y = "1.12", f"(ih-ih/zoom)*(1-{ez})"
    elif camera == "static":
        z = "1.02"
    else:  # drift: slow push with lateral travel
        z, x = f"1.04+0.06*{ez}", f"(iw-iw/zoom)*(0.35+0.3*{ez})"
    return f"zoompan=z='{z}':x='{x}':y='{y}':d=1:s={W}x{H}:fps={fps}"


def _prescale_image(src: str, dst: Path, W: int, H: int) -> Path:
    """Pre-scale stills once to 1.5x cover so zoompan jitter stays sub-pixel."""
    from PIL import Image
    with Image.open(src) as im:
        im = im.convert("RGB")
        tw, th = int(W * 1.5), int(H * 1.5)
        r = max(tw / im.width, th / im.height)
        im = im.resize((max(tw, int(im.width * r)), max(th, int(im.height * r))), Image.LANCZOS)
        l, t = (im.width - tw) // 2, (im.height - th) // 2
        im.crop((l, t, l + tw, t + th)).save(dst, quality=95)
    return dst


def _alpha_expr(a: float, b: float, f: float = 0.6) -> str:
    return (f"if(lt(t\\,{a:.2f})\\,0\\,if(lt(t\\,{a + f:.2f})\\,(t-{a:.2f})/{f}\\,"
            f"if(lt(t\\,{b - f:.2f})\\,1\\,if(lt(t\\,{b:.2f})\\,({b:.2f}-t)/{f}\\,0))))")


def render_scene(plan: ScenePlan, out: Path, workdir: Path, *, W: int, H: int, fps: int, ffmpeg_bin: str = "ffmpeg",
                 font_file: str = "", crf: int = 14) -> dict:
    workdir.mkdir(parents=True, exist_ok=True)
    if not plan.shots:
        raise SegmentError(f"escena {plan.index}: sin planos")
    D = plan.duration
    durs = snap_cuts([s.weight for s in plan.shots], D, plan.words, LEAD_IN)
    shots = plan.shots[:len(durs)]
    if len(durs) < len(plan.shots):
        # merged short shots: keep the first N
        pass
    args = [ffmpeg_bin, "-hide_banner", "-y", "-nostdin"]
    filters = []
    idx = 0
    for k, (sh, d) in enumerate(zip(shots, durs)):
        if sh.type == "image":
            pre = _prescale_image(sh.path, workdir / f"still_{k}.jpg", W, H)
            args += ["-loop", "1", "-framerate", str(fps), "-t", f"{d:.3f}", "-i", str(pre)]
            n = int(round(d * fps))
            filters.append(f"[{idx}:v]{_zoompan(sh.camera, n, W, H, fps)},setsar=1,format=yuv420p,trim=duration={d:.3f},setpts=PTS-STARTPTS[v{k}]")
            has_a = False
        elif sh.type == "video":
            need = d * sh.speed
            start = sh.in_s
            if sh.src_duration and start + need > sh.src_duration:
                start = max(0.0, sh.src_duration - need)
            loop = ["-stream_loop", "-1"] if sh.src_duration and need > sh.src_duration else []
            args += [*loop, "-ss", f"{start:.3f}", "-t", f"{need + 0.1:.3f}", "-i", sh.path]
            mv = {"pan_left": f"(iw-{W})*(1-t/{d:.3f})", "pan_right": f"(iw-{W})*t/{d:.3f}"}.get(sh.camera, f"(iw-{W})*(0.3+0.4*t/{d:.3f})")
            filters.append(
                f"[{idx}:v]setpts=(PTS-STARTPTS)/{sh.speed:.3f},scale={int(W * 1.08)}:{int(H * 1.08)}:force_original_aspect_ratio=increase:flags=lanczos,"
                f"crop={W}:{H}:x='{mv}':y='(ih-{H})/2',fps={fps},setsar=1,format=yuv420p,trim=duration={d:.3f},setpts=PTS-STARTPTS[v{k}]")
            has_a = sh.has_audio and 0.75 <= sh.speed <= 1.33
        else:  # motion graphic, already W×H
            args += ["-i", sh.path]
            fit = ""
            if sh.src_duration and sh.src_duration > d + 0.05:   # fit the whole animation into its slot (max 1.8x)
                fit = f"setpts=PTS*{max(1 / 1.8, d / sh.src_duration):.4f},"
            filters.append(f"[{idx}:v]{fit}scale={W}:{H},fps={fps},setsar=1,format=yuv420p,tpad=stop_mode=clone:stop_duration={d:.3f},"
                           f"trim=duration={d:.3f},setpts=PTS-STARTPTS[v{k}]")
            has_a = False
        vi = idx
        idx += 1
        if has_a:
            filters.append(f"[{vi}:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,atempo={sh.speed:.3f},"
                           f"volume=0.16,atrim=duration={d:.3f},apad=whole_dur={d:.3f},asetpts=PTS-STARTPTS[a{k}]")
        else:
            args += ["-f", "lavfi", "-t", f"{d:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
            filters.append(f"[{idx}:a]aformat=sample_fmts=fltp:channel_layouts=stereo,asetpts=PTS-STARTPTS[a{k}]")
            idx += 1
    n = len(durs)
    filters.append("".join(f"[v{k}][a{k}]" for k in range(n)) + f"concat=n={n}:v=1:a=1[vc][ac]")
    cube = write_cube(plan.grade, workdir / "grade.cube")
    chain = finishing_filters(cube.name, vignette=True, grain=3)
    # overlay texts (lower thirds), one per shot that requests it
    t0, draws = 0.0, []
    for k, (sh, d) in enumerate(zip(shots, durs)):
        if sh.overlay_text and font_file:
            tf = workdir / f"ov_{k}.txt"
            tf.write_text(sh.overlay_text.strip()[:120], encoding="utf-8")
            a, b = t0 + 0.4, t0 + d - 0.2
            fs = int(H * 0.034)
            draws.append(f"drawtext=fontfile='{font_file}':textfile={tf.name}:fontsize={fs}:fontcolor=0xF0E8D6:"
                         f"x=w*0.07:y=h*0.80:shadowcolor=black@0.7:shadowx=2:shadowy=2:alpha='{_alpha_expr(a, b)}'")
            draws.append(f"drawbox=x=iw*0.07:y=ih*0.80+{int(fs * 1.35)}:w=iw*0.06:h={max(2, H // 540)}:color=0xE2BA70@0.9:t=fill:"
                         f"enable='between(t,{a:.2f},{b:.2f})'")
        t0 += d
    fades = []
    if plan.fade_in_black:
        fades.append("fade=t=in:st=0:d=0.8")
    if plan.fade_out_black:
        fades.append(f"fade=t=out:st={D - 0.8:.3f}:d=0.8")
    vchain = ",".join([chain] + draws + fades)
    filters.append(f"[vc]{vchain}[vout]")
    filters.append(f"[ac]atrim=duration={D:.3f}[aout]")
    args += ["-filter_complex", ";".join(filters), "-map", "[vout]", "-map", "[aout]", "-t", f"{D:.3f}",
             "-c:v", "libx264", "-preset", os.environ.get("DV_SEGMENT_PRESET", "veryfast"), "-crf", str(crf), *ffmpeg_threads(),
             "-pix_fmt", "yuv420p", "-r", str(fps), "-c:a", "aac", "-b:a", "256k", "-ar", "48000", str(out)]
    _run(args, workdir)
    return {"path": str(out), "duration": D, "shot_durations": durs}


# ------------------------------------------------------------------ subtitles

def group_cues(words: list[dict], max_words: int = 9, max_chars: int = 46, max_dur: float = 4.5) -> list[dict]:
    cues, cur = [], []
    for w in words:
        cur.append(w)
        text = " ".join(x["w"] for x in cur)
        end_sentence = w["w"][-1:] in ".!?…"
        if len(cur) >= max_words or len(text) >= max_chars or end_sentence or (cur[-1]["end"] - cur[0]["start"]) >= max_dur \
                or (w["w"][-1:] in ",;:" and len(cur) >= 4):
            cues.append({"start": cur[0]["start"], "end": cur[-1]["end"], "text": text})
            cur = []
    if cur:
        cues.append({"start": cur[0]["start"], "end": cur[-1]["end"], "text": " ".join(x["w"] for x in cur)})
    for a, b in zip(cues, cues[1:]):          # avoid flicker: extend to next cue if gap small
        if 0 < b["start"] - a["end"] < 0.35:
            a["end"] = b["start"]
    return cues


def _ts(t: float, sep: str) -> str:
    ms = int(round(max(0, t) * 1000))
    h, ms = divmod(ms, 3600000); m, ms = divmod(ms, 60000); s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{ms:03d}"


def to_srt(cues: list[dict]) -> str:
    return "\n".join(f"{i}\n{_ts(c['start'], ',')} --> {_ts(c['end'], ',')}\n{c['text']}\n" for i, c in enumerate(cues, 1))


def to_vtt(cues: list[dict]) -> str:
    return "WEBVTT\n\n" + "\n".join(f"{_ts(c['start'], '.')} --> {_ts(c['end'], '.')}\n{c['text']}\n" for c in cues)


# ------------------------------------------------------------------ assembly

TRANSITIONS = {"cut": ("fade", 0.04), "dissolve": ("dissolve", 0.8), "fade": ("fade", 0.8), "fadeblack": ("fadeblack", 1.0),
               "wipeleft": ("wipeleft", 0.6), "smoothleft": ("smoothleft", 0.7), "circleopen": ("circleopen", 0.8)}


def assemble(segments: list[dict], out: Path, workdir: Path, *, W: int, H: int, fps: int, music: list[dict] | None = None,
             sfx: list[dict] | None = None, burn_subtitles: bool = False, font_name: str = "Inter",
             quality_crf: int = 18, ffmpeg_bin: str = "ffmpeg", encoder: str = "x264") -> dict:
    """segments: [{"path","duration","narration_path"|None,"narration_duration","words"|None,
                   "transition_out": key, "j_cut": bool}]  in order.
    music: [{"path","start","end","volume","in_s"}] absolute times; sfx: [{"path","at","volume"}]."""
    if not segments:
        raise SegmentError("no hay segmentos")
    workdir.mkdir(parents=True, exist_ok=True)
    args = [ffmpeg_bin, "-hide_banner", "-y", "-nostdin"]
    for s in segments:
        args += ["-i", s["path"]]
    f: list[str] = []
    # ---- video/ambient transitions
    offsets, cur_v, cur_a, t_end = [0.0], "[0:v]", "[0:a]", segments[0]["duration"]
    for k in range(1, len(segments)):
        tname, td = TRANSITIONS.get(segments[k - 1].get("transition_out", "dissolve"), TRANSITIONS["dissolve"])
        td = min(td, segments[k - 1]["duration"] / 3, segments[k]["duration"] / 3)
        off = t_end - td
        f.append(f"{cur_v}[{k}:v]xfade=transition={tname}:duration={td:.3f}:offset={off:.3f}[xv{k}]")
        f.append(f"{cur_a}[{k}:a]acrossfade=d={td:.3f}:c1=tri:c2=tri[xa{k}]")
        cur_v, cur_a = f"[xv{k}]", f"[xa{k}]"
        offsets.append(off)
        t_end = off + segments[k]["duration"]
    total = round(t_end, 3)
    nin = len(segments)
    # ---- narration
    narr_labels, all_words = [], []
    for k, s in enumerate(segments):
        if not s.get("narration_path"):
            continue
        shift = -0.35 if s.get("j_cut") and k > 0 else 0.0
        start = max(0.0, offsets[k] + LEAD_IN + shift)
        args += ["-i", s["narration_path"]]
        f.append(f"[{nin}:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,"
                 f"highpass=f=75,equalizer=f=3200:t=q:w=1.2:g=2,acompressor=threshold=-20dB:ratio=3:attack=8:release=180:makeup=2,"
                 f"adelay={int(start * 1000)}:all=1[n{k}]")
        narr_labels.append(f"[n{k}]")
        for w in s.get("words") or []:
            all_words.append({"w": w["w"], "start": round(w["start"] + start, 3), "end": round(w["end"] + start, 3)})
        nin += 1
    if narr_labels:
        f.append(f"{''.join(narr_labels)}amix=inputs={len(narr_labels)}:duration=longest:normalize=0,apad,atrim=duration={total:.3f}[narr]")
    else:
        f.append(f"anullsrc=r=48000:cl=stereo,atrim=duration={total:.3f}[narr]")
    # ---- music
    margs, mf = bed_filter(music or [], total, nin)
    args += margs
    f += mf
    nin += len(music or [])
    # ---- sfx
    sfx_labels = []
    for k, s in enumerate(sfx or []):
        args += ["-i", s["path"]]
        f.append(f"[{nin}:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,volume={s.get('volume', 0.5):.3f},"
                 f"adelay={int(s['at'] * 1000)}:all=1[fx{k}]")
        sfx_labels.append(f"[fx{k}]")
        nin += 1
    f.append("[narr]asplit=2[narr_mix][narr_key]")
    bus = ["[narr_mix]", f"{cur_a}"]
    if mf:
        f.append("[musicbed][narr_key]sidechaincompress=threshold=0.015:ratio=10:attack=25:release=600:makeup=1[mduck]")
        bus.append("[mduck]")
    else:
        f.append("[narr_key]anullsink")
    bus += sfx_labels
    f.append(f"{''.join(bus)}amix=inputs={len(bus)}:duration=first:normalize=0,"
             f"loudnorm=I=-14:TP=-1.5:LRA=11,alimiter=limit=0.89,aresample=48000,atrim=duration={total:.3f}[aout]")
    # ---- subtitles
    cues = group_cues(all_words) if all_words else []
    (workdir / "subs.srt").write_text(to_srt(cues), encoding="utf-8")
    (workdir / "subs.vtt").write_text(to_vtt(cues), encoding="utf-8")
    vout = cur_v
    if burn_subtitles and cues:
        f.append(f"{cur_v}subtitles=subs.srt:force_style='FontName={font_name},FontSize=13,Outline=1.2,Shadow=0.6,MarginV=34'[vsub]")
        vout = "[vsub]"
    args += ["-filter_complex", ";".join(f), "-map", vout, "-map", "[aout]"]
    if encoder == "nvenc":
        args += ["-c:v", "h264_nvenc", "-preset", "p6", "-cq", str(quality_crf), "-b:v", "0"]
    else:
        args += ["-c:v", "libx264", "-preset", os.environ.get("DV_FFMPEG_PRESET", "veryfast"), "-crf", str(quality_crf), *ffmpeg_threads(),
                 "-profile:v", "high", "-tune", "film"]
    args += ["-pix_fmt", "yuv420p", "-r", str(fps), "-g", str(fps * 2), "-c:a", "aac", "-b:a", "320k", "-ar", "48000",
             "-movflags", "+faststart", "-t", f"{total:.3f}", "master.mp4"]
    _run(args, workdir)
    return {"path": str(workdir / "master.mp4"), "duration": total, "offsets": offsets, "cues": len(cues),
            "srt": str(workdir / "subs.srt"), "vtt": str(workdir / "subs.vtt"), "words": len(all_words)}


def make_previews(segment: Path, outdir: Path, *, duration: float, ffmpeg_bin: str = "ffmpeg", height: int = 480,
                  sprite_frames: int = 12) -> dict:
    """Lightweight preview assets for the Live Studio: a 480p H.264 proxy, a poster
    frame and ONE sprite sheet (grouped thumbnails) instead of individual frames."""
    outdir.mkdir(parents=True, exist_ok=True)
    proxy, thumb, sprite = outdir / "preview.mp4", outdir / "thumb.jpg", outdir / "sprite.jpg"
    _run([ffmpeg_bin, "-hide_banner", "-y", "-nostdin", "-i", str(segment), "-vf", f"scale=-2:{height}", "-c:v", "libx264",
          "-preset", "veryfast", "-crf", "30", *ffmpeg_threads(), "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", str(proxy)], outdir)
    _run([ffmpeg_bin, "-hide_banner", "-y", "-nostdin", "-ss", f"{max(0.0, duration * 0.4):.2f}", "-i", str(segment), "-frames:v", "1",
          "-vf", "scale=640:-2", "-q:v", "4", str(thumb)], outdir)
    n = max(4, min(sprite_frames, int(duration)))
    interval = max(0.25, duration / n)
    cols = 4
    rows = (n + cols - 1) // cols
    _run([ffmpeg_bin, "-hide_banner", "-y", "-nostdin", "-i", str(proxy), "-vf",
          f"fps=1/{interval:.3f},scale=240:-2,tile={cols}x{rows}", "-frames:v", "1", "-q:v", "5", str(sprite)], outdir)
    return {"preview": proxy.name, "thumb": thumb.name, "sprite": sprite.name,
            "sprite_meta": {"cols": cols, "rows": rows, "count": n, "interval": round(interval, 3), "tile_w": 240}}


def extract_frame(src: Path, out: Path, t: float, height: int = 480, ffmpeg_bin: str = "ffmpeg") -> Path:
    """On-demand single-frame extraction (cached by caller)."""
    out.parent.mkdir(parents=True, exist_ok=True)
    _run([ffmpeg_bin, "-hide_banner", "-y", "-nostdin", "-ss", f"{max(0.0, t):.3f}", "-i", str(src), "-frames:v", "1",
          "-vf", f"scale=-2:{height}", "-q:v", "4", str(out)], out.parent, timeout=60)
    return out
