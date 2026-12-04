"""Job handlers. Each receives (ctx, job, hb) where hb(progress, stage) heartbeats
the lease and raises JobCancelled if the user cancelled. Handlers either return
a result dict or raise; they never report success for work that didn't happen."""
from __future__ import annotations

import shutil
import tempfile
from pathlib import Path
from typing import Callable

from .. import services as svc
from ..db import dumps, loads, new_id, now_iso
from ..media import analysis, probe as probe_mod, qc as qc_mod
from ..media.render import build_render_plan, run_render
from ..media.subtitles import cues_from_script
from ..planner import costs
from ..providers.tts import available_tts
from ..timeline import Clip, Settings, Timeline, Track, fit_to_duration

HB = Callable[[float | None, str | None], None]


class PermanentError(Exception):
    """Failure that retrying cannot fix (bad input, budget, missing provider)."""


# ---------------------------------------------------------------- ingest

def ingest_asset(ctx: svc.Context, job: dict, hb: HB) -> dict:
    aid = job["payload"]["asset_id"]
    a = ctx.db.one("SELECT * FROM assets WHERE id=?", (aid,))
    if not a:
        raise PermanentError("asset no encontrado")
    path = ctx.storage.local_path(a["storage_key"])
    hb(0.05, "analizando metadatos (ffprobe)")
    try:
        info = probe_mod.probe(path, ctx.settings.ffprobe_bin)
    except probe_mod.ProbeError as e:
        ctx.db.update("assets", aid, {"kind": "other", "probe_json": dumps({"error": str(e)})})
        raise PermanentError(f"archivo no reconocido como medio: {e}") from e
    qclass = probe_mod.quality_class(info.width, info.height)
    ctx.db.update("assets", aid, {
        "kind": info.kind, "duration_s": info.duration_s, "width": info.width, "height": info.height, "fps": info.fps,
        "has_audio": int(info.has_audio), "quality_class": qclass, "probe_json": dumps(info.to_dict())})
    base = f"projects/{a['project_id']}/assets/{aid}"
    tmp = Path(tempfile.mkdtemp(dir=ctx.settings.work_dir))
    analysis_out: dict = loads(a["analysis_json"])
    try:
        if info.kind in ("video", "image"):
            hb(0.2, "generando miniatura")
            at = min(1.0, (info.duration_s or 0) / 3)
            thumb = analysis.make_thumbnail(path, tmp / "thumb.jpg", at, kind=info.kind, ffmpeg_bin=ctx.settings.ffmpeg_bin)
            ctx.storage.put_file(f"{base}/thumb.jpg", thumb)
            ctx.db.update("assets", aid, {"thumb_key": f"{base}/thumb.jpg"})
        if info.kind == "video":
            hb(0.35, "detectando cambios de plano")
            cuts = analysis.detect_scenes(path, ffmpeg_bin=ctx.settings.ffmpeg_bin)
            analysis_out["scene_cuts"] = cuts
            analysis_out["shots"] = analysis.shots_from_cuts(info.duration_s or 0, cuts)
            hb(0.6, "generando proxy 540p")
            proxy = analysis.make_proxy(path, tmp / "proxy.mp4", ffmpeg_bin=ctx.settings.ffmpeg_bin)
            ctx.storage.put_file(f"{base}/proxy.mp4", proxy)
            ctx.db.update("assets", aid, {"proxy_key": f"{base}/proxy.mp4"})
        if info.has_audio and info.duration_s:
            hb(0.85, "detectando silencios")
            sil = analysis.detect_silences(path, ffmpeg_bin=ctx.settings.ffmpeg_bin, duration=info.duration_s)
            analysis_out["silences"] = sil
            analysis_out["speech_segments"] = analysis.speech_segments(info.duration_s, sil)
            silent_total = sum(e - s for s, e in sil)
            analysis_out["silence_ratio"] = round(silent_total / info.duration_s, 3)
        ctx.db.update("assets", aid, {"analysis_json": dumps(analysis_out)})
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return {"asset_id": aid, "kind": info.kind, "quality_class": qclass, "duration_s": info.duration_s}


# ---------------------------------------------------------------- auto edit

def _segments_for(asset: dict) -> list[tuple[float, float]]:
    an = loads(asset["analysis_json"])
    dur = asset["duration_s"] or 0
    speech = an.get("speech_segments")
    if speech and an.get("silence_ratio", 0) > 0.05 and an.get("silence_ratio", 1) < 0.9:
        return [tuple(s) for s in speech]          # talking footage: silence removal
    shots = an.get("shots")
    if shots and len(shots) > 1:
        return [tuple(s) for s in shots]           # b-roll: scene-based shots
    return [(0.0, dur)] if dur else []


def build_auto_timeline(ctx: svc.Context, pid: str, *, target: float, aspect: str, resolution: str, fps: int,
                        script: str | None, asset_ids: list[str] | None = None) -> tuple[Timeline, list[str]]:
    notes: list[str] = []
    rows = ctx.db.all("SELECT * FROM assets WHERE project_id=? AND origin IN ('upload','tts','generated','stock') "
                      "ORDER BY created_at", (pid,))
    visual = [r for r in rows if r["kind"] in ("video", "image") and (not asset_ids or r["id"] in asset_ids)]
    audio = [r for r in rows if r["kind"] == "audio"]
    if not visual:
        raise PermanentError("no hay vídeos ni imágenes en el proyecto")
    import re
    music = [a for a in audio if re.search(r"music|musica|song|track|beat", a["filename"], re.I)]
    voice = [a for a in audio if a not in music]
    if voice and voice[0]["duration_s"]:
        target = float(voice[0]["duration_s"])
        notes.append(f"Duración ajustada a la voz en off ({target:.1f}s)")

    per_asset = target / len(visual)
    queues = {a["id"]: list(_segments_for(a)) for a in visual if a["kind"] == "video"}
    main: list[Clip] = []
    total = 0.0
    for a in visual:
        if a["kind"] == "image":
            d = min(max(2.0, per_asset), 6.0)
            main.append(Clip(asset_id=a["id"], in_s=0, out_s=round(d, 3), label=a["filename"]))
            total += d
            continue
        budget = per_asset
        q = queues[a["id"]]
        while q and budget > 0.3:
            s, e = q.pop(0)
            take = min(e - s, budget)
            if take < 0.4:
                continue
            main.append(Clip(asset_id=a["id"], in_s=round(s, 3), out_s=round(s + take, 3), label=a["filename"]))
            budget -= take
            total += take
    # second pass: fill remaining time with unused segments
    for a in visual:
        q = queues.get(a["id"], [])
        while q and total < target - 0.3:
            s, e = q.pop(0)
            take = min(e - s, target - total)
            if take >= 0.4:
                main.append(Clip(asset_id=a["id"], in_s=round(s, 3), out_s=round(s + take, 3), label=a["filename"]))
                total += take
    if total < target - 0.3:
        # stretch images if any, else accept shorter programme and say so
        imgs = [c for c in main if next(v for v in visual if v["id"] == c.asset_id)["kind"] == "image"]
        if imgs:
            extra = (target - total) / len(imgs)
            for c in imgs:
                c.out_s = round(c.out_s + extra, 3)
            total = target
        else:
            notes.append(f"Material insuficiente: el vídeo dura {total:.1f}s en lugar de {target:.1f}s")
            target = total

    tl = Timeline(settings=Settings(aspect=aspect, resolution=resolution, fps=fps))
    tl.main.clips = main
    tl = fit_to_duration(tl, target)
    if voice:
        for c in tl.main.clips:
            c.volume = 0.2   # keep ambience under narration
        tl.tracks.append(Track(id="A1", kind="audio", role="voiceover",
                               clips=[Clip(asset_id=voice[0]["id"], start=0, in_s=0,
                                           out_s=round(min(voice[0]["duration_s"], tl.duration), 3), label=voice[0]["filename"])]))
    if music and music[0]["duration_s"]:
        tl.tracks.append(Track(id="A2", kind="audio", role="music",
                               clips=[Clip(asset_id=music[0]["id"], start=0, in_s=0,
                                           out_s=round(min(music[0]["duration_s"], tl.duration), 3), volume=0.5,
                                           label=music[0]["filename"])]))
    if script:
        tl.cues = cues_from_script(script, 0.0, tl.duration)
        notes.append("Subtítulos sincronizados proporcionalmente al guion (sin ASR)")
    notes.append(f"{len(tl.main.clips)} cortes, {tl.duration:.1f}s")
    return tl, notes


def auto_edit(ctx: svc.Context, job: dict, hb: HB) -> dict:
    p = job["payload"]
    hb(0.1, "seleccionando segmentos")
    tl, notes = build_auto_timeline(ctx, job["project_id"], target=float(p.get("duration_s") or 30),
                                    aspect=p.get("aspect", "9:16"), resolution=p.get("resolution", "1080p"),
                                    fps=int(p.get("fps", 30)), script=p.get("script"), asset_ids=p.get("asset_ids"))
    v = svc.save_timeline(ctx, job["project_id"], tl, author="ai", note="edición automática: " + "; ".join(notes))
    return {"timeline_version": v, "notes": notes, "duration_s": tl.duration}


# ---------------------------------------------------------------- render

def render(ctx: svc.Context, job: dict, hb: HB) -> dict:
    p = job["payload"]
    pid = job["project_id"]
    project = ctx.db.one("SELECT * FROM projects WHERE id=?", (pid,))
    version = int(p["timeline_version"])
    tl = svc.get_timeline(ctx, pid, version)
    if tl is None:
        raise PermanentError(f"timeline v{version} no existe")
    if p.get("aspect"):
        tl.settings.aspect = p["aspect"]
    resolution = p.get("resolution") or tl.settings.resolution
    tl.settings.resolution = resolution
    if p.get("fps"):
        tl.settings.fps = int(p["fps"])
    errs = svc.validate_timeline_assets(ctx, pid, tl)
    if errs:
        raise PermanentError("; ".join(errs))

    est = costs.estimate_render(tl.duration, resolution, tl.settings.fps)
    est.pop("_detail")
    est_total = sum(est.values())
    try:
        costs.guard(est_total, project["budget_usd"], svc.spent_usd(ctx, pid))
    except costs.BudgetExceeded as e:
        raise PermanentError(str(e)) from e
    svc.record_cost(ctx, pid, job["id"], "render", "estimate", est_total, **est)

    refs = svc.asset_refs(ctx, pid, tl.asset_ids())
    plan = build_render_plan(tl, refs, "output.mp4", quality_mode=project["quality_mode"],
                             subtitle_font=ctx.settings.subtitle_font,
                             encoder="nvenc" if p.get("encoder") == "nvenc" else "x264")
    workdir = Path(tempfile.mkdtemp(prefix="render_", dir=ctx.settings.work_dir))
    import time
    t0 = time.monotonic()
    try:
        hb(0.02, f"renderizando {plan.width}x{plan.height} @{plan.fps}")
        out = run_render(plan, workdir, ctx.settings.ffmpeg_bin, on_progress=lambda f: hb(0.02 + f * 0.8, None))
        elapsed = time.monotonic() - t0
        hb(0.85, "control de calidad")
        report = qc_mod.run_qc(out, {"width": plan.width, "height": plan.height, "fps": plan.fps, "duration": plan.duration},
                               ffmpeg_bin=ctx.settings.ffmpeg_bin, ffprobe_bin=ctx.settings.ffprobe_bin,
                               platform=p.get("platform"))
        hb(0.95, "guardando")
        label = p.get("platform") or tl.settings.aspect.replace(":", "x")
        fname = f"render_v{version}_{label}_{resolution}.mp4"
        aid = svc.register_file_asset(ctx, pid, out, fname, origin="render", kind="video")
        info = probe_mod.probe(out, ctx.settings.ffprobe_bin)
        ctx.db.update("assets", aid, {"duration_s": info.duration_s, "width": info.width, "height": info.height,
                                      "fps": info.fps, "has_audio": int(info.has_audio), "mime": "video/mp4",
                                      "quality_class": probe_mod.quality_class(info.width, info.height),
                                      "probe_json": dumps(info.to_dict())})
        if "subs.srt" in plan.files:
            srt = workdir / "subs.srt"
            svc.register_file_asset(ctx, pid, srt, fname.replace(".mp4", ".srt"), origin="render", kind="subtitle")
    finally:
        shutil.rmtree(workdir, ignore_errors=True)

    # actual CPU cost from wall time × allotted vCPUs (single worker assumption: os.cpu_count())
    import os
    vcpus = os.cpu_count() or 1
    actual = elapsed * vcpus / 3600 * costs.prices()["cpu_vcpu_hour"]
    svc.record_cost(ctx, pid, job["id"], "render_cpu", "actual", actual, wall_s=round(elapsed, 2), vcpus=vcpus)
    rid = new_id("rnd_")
    ctx.db.insert("renders", {"id": rid, "project_id": pid, "job_id": job["id"], "timeline_version": version,
                              "preset": f"{tl.settings.aspect}/{resolution}/{tl.settings.fps}",
                              "output_asset_id": aid, "quality_report_json": dumps(plan.quality_report),
                              "qc_report_json": dumps(report), "created_at": now_iso()})
    svc.touch_project(ctx, pid, status="rendered")
    if job.get("owner_id"):
        ctx.db.notify(job["owner_id"], "render_done", f"Render listo: {project['name']}",
                      f"{plan.quality_report['label']} · QC {report['score']}/100", link=f"/#/project/{pid}")
    return {"render_id": rid, "asset_id": aid, "quality": plan.quality_report, "qc": report,
            "render_seconds": round(elapsed, 2)}


# ---------------------------------------------------------------- tts

def tts(ctx: svc.Context, job: dict, hb: HB) -> dict:
    p = job["payload"]
    from ..credentials import Credentials
    providers = available_tts(Credentials(ctx.db, ctx.secrets, job.get("owner_id")))
    prov = providers.get(p.get("provider", "openai"))
    if not prov:
        raise PermanentError("No hay proveedor de TTS configurado (OPENAI_API_KEY)")
    text = p["text"]
    est = costs.estimate_tts(len(text))
    project = ctx.db.one("SELECT budget_usd FROM projects WHERE id=?", (job["project_id"],))
    try:
        costs.guard(est, project["budget_usd"], svc.spent_usd(ctx, job["project_id"]))
    except costs.BudgetExceeded as e:
        raise PermanentError(str(e)) from e
    tmp = Path(tempfile.mkdtemp(dir=ctx.settings.work_dir))
    try:
        hb(0.2, f"sintetizando voz ({prov.name})")
        res = prov.synthesize(text, tmp / "voiceover.wav", voice=p.get("voice"), language=p.get("language", "es-ES"),
                              style={"instructions": p.get("instructions")} if p.get("instructions") else None)
        aid = svc.register_file_asset(ctx, job["project_id"], res.path, res.path.name, origin="tts", kind="audio")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    svc.record_cost(ctx, job["project_id"], job["id"], "tts", "actual", est, chars=len(text), provider=prov.name)
    ingest_asset(ctx, {"payload": {"asset_id": aid}}, hb)
    return {"asset_id": aid}


# ---------------------------------------------------------------- blueprint execution

def execute_blueprint(ctx: svc.Context, job: dict, hb: HB) -> dict:
    bp_row = ctx.db.one("SELECT * FROM blueprints WHERE id=?", (job["payload"]["blueprint_id"],))
    if not bp_row:
        raise PermanentError("blueprint no encontrado")
    bp = loads(bp_row["data_json"])
    req = bp["request"]
    versions = bp["sections"]["platform_versions"]["value"]
    hb(0.1, "montando timeline")
    first = versions[0]
    tl, notes = build_auto_timeline(ctx, job["project_id"], target=float(req.get("duration_s") or 30),
                                    aspect=first["aspect"], resolution=first["resolution"], fps=int(req.get("fps", 30)),
                                    script=bp.get("script_text"))
    v = svc.save_timeline(ctx, job["project_id"], tl, author="ai", note="desde blueprint: " + "; ".join(notes))
    hb(0.5, "encolando renders por plataforma")
    seen, render_jobs = set(), []
    for ver in versions:
        key = (ver["aspect"], ver["resolution"])
        if key in seen:
            continue
        seen.add(key)
        render_jobs.append(ctx.queue.enqueue("render", {"timeline_version": v, "aspect": ver["aspect"],
                                                        "resolution": ver["resolution"], "platform": ver["platform"]},
                                             project_id=job["project_id"], owner_id=job.get("owner_id"), priority=5))
    ctx.db.update("blueprints", bp_row["id"], {"status": "executed"})
    return {"timeline_version": v, "notes": notes, "render_jobs": render_jobs}


def agent_task(ctx, job, hb):
    from ..agents.orchestrator import run_task
    return run_task(ctx, job, hb)


def intel_followup(ctx, job, hb):
    from ..agents.market import followup
    return followup(ctx, job, hb)


def director_turn(ctx, job, hb):
    from ..agents.director_agent import turn
    return turn(ctx, job, hb)


HANDLERS = {
    "agent_task": agent_task,
    "director_turn": director_turn,
    "intel_followup": intel_followup,
    "ingest_asset": ingest_asset,
    "auto_edit": auto_edit,
    "render": render,
    "tts": tts,
    "execute_blueprint": execute_blueprint,
}
