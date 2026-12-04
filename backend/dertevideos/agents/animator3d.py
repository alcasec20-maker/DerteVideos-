"""Animator 3D (agent 07): natural language → validated scene spec → Blender sketch → render → FFmpeg → library.

Cost policy: Blender runs locally (no API spend; only CPU time, recorded as render cost). It is preferred over
Runway whenever a stylised 3D render conveys the shot equally well (reconstructions, objects, architecture,
maps, stylised characters). Real timing from the sketch render decides whether the final render fits the
time limit on this server; otherwise quality is reduced or the shot falls back, and the reason is recorded.
"""
from __future__ import annotations

import shutil
import tempfile
import time
from pathlib import Path

from .. import library
from ..db import dumps
from ..media.blender import engine, spec as bspec
from ..planner import costs
from .runtime import Runtime

SYSTEM = """Eres el Agente 07 de DerteVideos, director de animación 3D. Conviertes la descripción de un plano en una escena
para un motor Blender controlado. Solo puedes usar: primitivas (cube, sphere, ico, cylinder, cone, prism, plane, torus),
presets estilizados (column, arch, wall, temple, tower, house, tree, rock, mountain, road, river, ship), personajes
estilizados (cuerpo, cabeza, extremidades; accesorio helmet/crown/hat; pose stand/walk/raise_arm), terreno (plano con
material o textura de la biblioteca), texto 3D y modelos de la biblioteca (solo los model_asset listados).
Unidades en metros, Z hacia arriba, el suelo en z=0. Tiempos en segundos dentro de la duración del plano.
Diseña composición cinematográfica: cámara con 2–4 keyframes (location + look_at) y movimiento suave coherente con el
plano; 1–3 luces con intención (sol cálido de atardecer, luz de relleno fría…); materiales con la paleta de la Biblia
Visual. Escenas sobrias y legibles: 5–40 objetos. No inventes model_asset que no estén en la lista; deja model_asset vacío
si no usas modelos. Rotaciones en grados."""

SUITABLE_HINT = ("reconstrucción, maqueta, arquitectura, objeto, mapa 3D, diagrama espacial, batalla esquemática, "
                 "personajes estilizados, procesos técnicos")


def _resolver(rt: Runtime, allowed_kinds, exts):
    def resolve(lid: str) -> str | None:
        if not lid:
            return None
        r = rt.ctx.db.one("SELECT id, kind, filename FROM library_assets WHERE id=? AND owner_id=?", (lid, rt.owner))
        if not r or r["kind"] not in allowed_kinds or not r["filename"].lower().endswith(exts):
            return None
        try:
            return str(library.local_path(rt.ctx, lid))
        except KeyError:
            return None
    return resolve


def plan(rt: Runtime, brief: str, *, seconds: float, task_id: str | None, agent: str = "animator") -> dict:
    sb = (rt.spec.get("director") or {}).get("style_bible") or {}
    models = [{"model_asset": r["id"], "descripcion": (r["description"] or r["filename"])[:160]}
              for r in library.search(rt.ctx, rt.owner, brief, kinds=["model3d", "character", "set"], limit=8, min_score=0.1)
              if r["filename"].lower().endswith(bspec.MODEL_EXT)]
    textures = [{"texture_asset": r["id"], "descripcion": (r["description"] or r["filename"])[:120]}
                for r in library.search(rt.ctx, rt.owner, brief, kinds=["texture", "map"], limit=5, min_score=0.1)]
    return rt.llm(agent, system=SYSTEM, tool="blender_scene", schema=bspec.SCHEMA, task_id=task_id, max_tokens=6000,
                  prompt={"plano": brief, "duracion_s": round(seconds, 2), "biblia_visual": {k: sb.get(k) for k in (
                      "visual_style", "palette", "characters", "default_grade") if sb.get(k)},
                      "modelos_biblioteca": models, "texturas_biblioteca": textures})


def render_shot(rt: Runtime, brief: str, *, scene: int | None, k: int, seconds: float, task_id: str | None,
                hb=None, agent: str = "animator", raw_spec: dict | None = None) -> dict:
    """Full pipeline. Raises engine.BlenderError / bspec.SpecError on failure (caller decides the fallback)."""
    from ..media.locks import heavy_slot
    W, H, fps = _size(rt)
    mh = engine.max_height()
    rh = min(H, mh)
    rw = int(round(W * rh / H / 2) * 2)
    seconds = max(1.0, min(20.0, seconds))
    raw = raw_spec or plan(rt, brief, seconds=seconds, task_id=task_id, agent=agent)
    job = bspec.normalise(raw, duration_s=seconds, fps=fps, resolution=(rw, rh),
                          resolve_model=_resolver(rt, {"model3d", "character", "set"}, bspec.MODEL_EXT),
                          resolve_texture=_resolver(rt, {"texture", "map", "image"}, (".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff")))
    tag = f"s{scene:03d}_{k}" if scene is not None else f"x{int(time.time())}"
    thumbs = f"productions/{rt.pid}/thumbs"
    # 1) sketch: quick low-res still to validate the look and measure real render speed on this machine
    sk_res = (max(64, rw // 3 // 2 * 2), max(36, rh // 3 // 2 * 2))
    sk_job = {**job, "resolution": list(sk_res), "mode": "sketch",
              "render": {"samples": max(4, engine.samples() // 4), "device": engine.device(), "threads": engine.threads(), "bounces": 2}}
    if hb:
        hb(None, "Blender: boceto 3D")
    with heavy_slot(rt.ctx.settings.data_dir):
        info, work = engine.run_job(sk_job, timeout=600)
    sketch_key = f"{thumbs}/{tag}_blender_sketch.png"
    try:
        rt.ctx.storage.put_file(sketch_key, work / "out" / "sketch.png")
    finally:
        shutil.rmtree(work, ignore_errors=True)
    rt.event("blender_sketch", f"Boceto 3D{f' · escena {scene}' if scene else ''}: {job.get('title') or brief[:60]}", scene=scene,
             agent=agent, thumb=sketch_key)
    # 2) time budget from the measured sketch speed (pixels × samples scale ~linearly on CPU)
    nframes = int(round(seconds * fps))
    scale = (rw * rh) / (sk_res[0] * sk_res[1]) * engine.samples() / max(1, sk_job["render"]["samples"])
    est_s = info["seconds_per_frame"] * scale * nframes
    smp, note = engine.samples(), ""
    limit = engine.max_minutes() * 60
    if est_s > limit:
        smp = max(4, int(smp * limit / est_s))
        est_s = est_s * smp / engine.samples()
        note = f"muestras reducidas a {smp} para ajustarse a {int(limit / 60)} min"
    if est_s > limit * 1.5:
        raise engine.BlenderError(f"Render estimado {est_s / 60:.0f} min en este servidor (límite {limit / 60:.0f} min)")
    # 3) final render with live progress (frames → Live Studio)
    last = {"t": 0.0}

    def on_line(line: str, work: Path):
        if not line.startswith("DVFRAME"):
            if hb and line.startswith("DVSTAGE"):
                hb(None, "Blender: " + line[8:][:80])
            return
        _, i, n = line.split()
        i, n = int(i), int(n)
        if hb:
            hb(None, f"Blender: fotograma {i}/{n}")
        now = time.time()
        if now - last["t"] > 8 or i == n:
            last["t"] = now
            fr = sorted((work / "out" / "frames").glob("f_*.png"))
            if fr:
                key = f"{thumbs}/{tag}_blender_live.jpg"
                _jpeg(fr[-1], rt.ctx.storage.local_path(key))
                rt.event("blender_frame", f"Blender · fotograma {i}/{n}{f' · escena {scene}' if scene else ''}", scene=scene,
                         agent=agent, thumb=key, frame=i, frames=n)

    rjob = {**job, "mode": "render", "save_blend": True, "export_glb": True,
            "render": {"samples": smp, "device": engine.device(), "threads": engine.threads(), "bounces": 4}}
    t0 = time.time()
    with heavy_slot(rt.ctx.settings.data_dir):
        info, work = engine.run_job(rjob, on_line=on_line, timeout=limit * 1.6)
        try:
            out = Path(tempfile.mkdtemp(dir=rt.workdir("blender"))) / f"{tag}.mp4"
            engine.encode(work / "out" / "frames", out, fps=fps, width=W, height=H, ffmpeg_bin=rt.ctx.settings.ffmpeg_bin)
            render_s = time.time() - t0
            cpu_cost = render_s / 3600 * costs.prices()["cpu_vcpu_hour"] * engine.threads()
            rt.charge(agent, "render_cpu", "render", cpu_cost, scene=scene, task_id=task_id, engine="blender",
                      seconds=round(render_s, 1), frames=info.get("frames"))
            tags = ["blender", "3d", "render", *brief.lower().split()[:12]]
            lid, _ = library.add_to_library(rt.ctx, rt.owner, out, kind="animation", provider="blender", license="own",
                                            tags=tags, description=f"Render 3D (Blender): {brief}"[:4000], style="3d",
                                            acquisition_cost_usd=round(cpu_cost, 4))
            extra = {}
            for fname, kind in (("scene.blend", "model3d"), ("scene.glb", "model3d")):
                p = work / "out" / fname
                if p.is_file():
                    xid, _ = library.add_to_library(rt.ctx, rt.owner, p, kind=kind, provider="blender", license="own",
                                                    filename=f"{tag}_{fname}", tags=tags + [fname.split(".")[-1]],
                                                    description=f"Escena Blender ({fname}): {brief}"[:4000], style="3d")
                    extra[fname] = xid
        finally:
            shutil.rmtree(work, ignore_errors=True)
    rt.event("blender_done", f"Render 3D terminado{f' · escena {scene}' if scene else ''} ({info.get('frames')} fotogramas, "
                             f"{render_s / 60:.1f} min)", scene=scene, agent=agent, library_id=lid)
    lib = rt.ctx.db.one("SELECT * FROM library_assets WHERE id=?", (lid,))
    library.record_usage(rt.ctx, lid, production_id=rt.pid, project_id=rt.project_id, scene=scene)
    rt.ctx.db.execute("UPDATE library_assets SET vision_json=? WHERE id=?",
                      (dumps({"blender_spec": job, "blend_asset": extra.get("scene.blend"), "glb_asset": extra.get("scene.glb"),
                              "render_resolution": [rw, rh], "samples": smp}), lid))
    return {"type": "motion", "library_id": lid, "path": str(library.local_path(rt.ctx, lid)), "in_s": 0.0,
            "src_duration": seconds, "width": rw, "height": rh, "provider": "blender", "license": "own", "has_audio": False,
            "note": "render 3D Blender" + (f" ({rw}×{rh} reescalado)" if rh < H else "") + (f"; {note}" if note else ""),
            "blend_asset": extra.get("scene.blend"), "glb_asset": extra.get("scene.glb"), "sketch": sketch_key}


def _jpeg(src: Path, dst: Path) -> None:
    from PIL import Image
    dst.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(src) as im:
        im = im.convert("RGB")
        im.thumbnail((640, 640))
        im.save(dst, "JPEG", quality=80)


def _size(rt: Runtime):
    from .workers import _size as s
    return s(rt)
