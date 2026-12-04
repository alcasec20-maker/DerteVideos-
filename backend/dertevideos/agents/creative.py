"""Creative control during production: natural-language changes to ONE scene.

plan()    : Claude interprets the request against the scene and the Visual Bible and
            decides what must change (narration / shots / grade / camera / transition);
            the extra cost is estimated BEFORE anything paid runs. Stored as a plan.
apply()   : snapshots the current scene version, applies the plan, and reopens only
            the affected tasks (narration and/or visuals) + render, then re-assembles.
restore() : brings back a previous version (render cache makes it nearly free).
"""
from __future__ import annotations

import uuid

from ..db import dumps, loads, now_iso
from ..planner import costs
from ..providers.llm import compact
from . import schemas
from .runtime import Runtime
from .schemas import B, S, SA, obj

MOD_SCHEMA = obj({
    "understood": S,
    "change_narration": B, "new_narration": S,
    "change_visuals": B, "shots": {"type": "array", "items": schemas.SHOT},
    "grade": {"type": "string", "enum": ["keep", "neutral", "warm_epic", "teal_orange", "cold_dramatic", "archive_sepia", "night_blue"]},
    "camera_speed": {"type": "string", "enum": ["keep", "slower", "faster"]},
    "transition_out": {"type": "string", "enum": ["keep", "cut", "dissolve", "fadeblack", "fade", "smoothleft"]},
    "affected": SA,
})

SYSTEM = """Eres el director de DerteVideos. El usuario pide un cambio concreto en UNA escena ya planificada o producida.
Decide el cambio mínimo necesario respetando la Biblia Visual: si basta con etalonaje, velocidad de cámara o transición,
NO cambies narración ni planos (evita costes). Cambia la narración solo si el usuario lo pide o es imprescindible; cambia los
planos solo si el cambio es visual (devuelve entonces la lista completa de planos nueva). Responde en español."""


def _scene(rt: Runtime, n: int) -> tuple[dict, int]:
    qc = rt.task_output("qc_review")
    for i, s in enumerate(qc.get("scenes", [])):
        if s["scene"] == n:
            return s, i
    raise ValueError("Escena no encontrada")


def plan(ctx, pid: str, n: int, instruction: str) -> dict:
    rt = Runtime(ctx, pid)
    sc, _ = _scene(rt, n)
    out = rt.llm("director", system=SYSTEM, tool="scene_modification", schema=MOD_SCHEMA, max_tokens=5000,
                 prompt=compact({"peticion": instruction, "escena": sc, "biblia_visual": rt.spec.get("visual_bible"),
                                 "proveedores": {"imagen": "image" in rt.providers.generators, "video": "video" in rt.providers.generators}}))
    p = costs.prices()
    est, lines = 0.0, {}
    if out["change_narration"] and out["new_narration"].strip():
        tts_key = "elevenlabs_per_1k_chars" if "elevenlabs" in rt.providers.tts else "tts_per_1k_chars"
        lines["narración"] = round(len(out["new_narration"]) / 1000 * p[tts_key], 3)
    if out["change_visuals"] and out["shots"]:
        from ..providers.openai_suite import PRICE
        gi = sum(1 for s in out["shots"] if s["visual_type"] in ("generated_image", "generated_video"))
        gv = sum(1 for s in out["shots"] if s["visual_type"] == "generated_video")
        lines["imágenes IA"] = round(gi * PRICE["image_high"], 3)
        if gv:
            lines["vídeo IA"] = round(gv * 5 * p["video_gen_per_second"], 3)
        lines["análisis visual"] = round(len(out["shots"]) * PRICE["vision_call"], 3)
    lines["render escena"] = round(sum(v for k, v in costs.estimate_render(20, rt.settings.get("resolution", "4k"), 24).items()
                                       if not k.startswith("_")), 3)
    est = round(sum(lines.values()), 3)
    pid_ = uuid.uuid4().hex[:12]
    plans = rt.state().get("mod_plans") or {}
    plans[pid_] = {"scene": n, "instruction": instruction[:1000], "plan": out, "estimate": est, "lines": lines, "at": now_iso()}
    rt.set_state("mod_plans", dict(list(plans.items())[-10:]))
    return {"plan_id": pid_, "understood": out["understood"], "affected": out["affected"], "estimate_usd": est, "lines": lines,
            "changes": {"narration": out["change_narration"], "visuals": out["change_visuals"], "grade": out["grade"],
                        "camera_speed": out["camera_speed"], "transition_out": out["transition_out"]}}


def _snapshot(rt: Runtime, n: int, sc: dict, reason: str) -> None:
    versions = rt.state().get("scene_versions") or {}
    lst = versions.get(str(n), [])
    lst.append({"v": len(lst) + 1, "scene": sc, "visuals": rt.task_output(f"scene:{n}:visuals"),
                "narration": rt.task_output(f"scene:{n}:narration"), "render": rt.task_output(f"scene:{n}:render"),
                "reason": reason, "at": now_iso()})
    versions[str(n)] = lst[-8:]
    rt.set_state("scene_versions", versions)


def _save_scene(rt: Runtime, idx: int, sc: dict) -> None:
    qc = rt.task_output("qc_review")
    qc["scenes"][idx] = sc
    rt.ctx.db.execute("UPDATE production_tasks SET output_json=? WHERE production_id=? AND key='qc_review'", (dumps(qc), rt.pid))


def _reopen(ctx, pid: str, n: int, narration: bool, visuals: bool, exclude: list | None = None) -> None:
    from . import orchestrator
    if narration:
        ctx.db.execute("UPDATE production_tasks SET status='pending', attempts=0, input_json='{}' WHERE production_id=? AND key=?",
                       (pid, f"scene:{n}:narration"))
    if visuals:
        ctx.db.execute("UPDATE production_tasks SET status='pending', attempts=0, input_json=? WHERE production_id=? AND key=?",
                       (dumps({"exclude": exclude or []}), pid, f"scene:{n}:visuals"))
    ctx.db.execute("UPDATE production_tasks SET status='pending', attempts=0 WHERE production_id=? AND key IN (?, 'assemble', 'delivery')",
                   (pid, f"scene:{n}:render"))
    ctx.db.execute("UPDATE productions SET status='running', finished_at=NULL, updated_at=? WHERE id=? AND status IN "
                   "('completed','failed','running','assembling')", (now_iso(), pid))
    orchestrator.advance(ctx, pid)


def apply(ctx, pid: str, plan_id: str) -> dict:
    rt = Runtime(ctx, pid)
    plans = rt.state().get("mod_plans") or {}
    pl = plans.get(plan_id)
    if not pl:
        raise ValueError("Plan no encontrado o caducado")
    n, out = pl["scene"], pl["plan"]
    sc, idx = _scene(rt, n)
    _snapshot(rt, n, sc, pl["instruction"])
    new = dict(sc)
    nar = bool(out["change_narration"] and out["new_narration"].strip())
    vis = bool(out["change_visuals"] and out["shots"])
    if nar:
        new["narration"] = out["new_narration"].strip()
    if vis:
        new["shots"] = out["shots"]
    if out["grade"] != "keep":
        new["grade"] = out["grade"]
    if out["transition_out"] != "keep":
        new["transition_out"] = out["transition_out"]
    if out["camera_speed"] != "keep":
        f = 0.8 if out["camera_speed"] == "slower" else 1.25
        new["shots"] = [{**s, "speed": round(min(1.5, max(0.5, float(s.get("speed") or 1) * f)), 2)} for s in new["shots"]]
        vis = vis or True   # speed lives in resolved shots → re-resolve (library/cache make this free)
    _save_scene(rt, idx, new)
    rt.event("scene_modified", f"Escena {n}: {pl['instruction'][:120]}", scene=n, agent="director")
    plans.pop(plan_id, None)
    rt.set_state("mod_plans", plans)
    _reopen(ctx, pid, n, nar, vis)
    return {"scene": n, "narration": nar, "visuals": vis}


def restore(ctx, pid: str, n: int, version: int) -> dict:
    rt = Runtime(ctx, pid)
    versions = (rt.state().get("scene_versions") or {}).get(str(n), [])
    v = next((x for x in versions if x["v"] == version), None)
    if not v:
        raise ValueError("Versión no encontrada")
    sc, idx = _scene(rt, n)
    _snapshot(rt, n, sc, f"antes de restaurar v{version}")
    _save_scene(rt, idx, v["scene"])
    # put back the stored outputs: cached segment + narration means no new paid work
    for key, out in (("visuals", v["visuals"]), ("narration", v["narration"])):
        if out:
            ctx.db.execute("UPDATE production_tasks SET output_json=?, status='done' WHERE production_id=? AND key=?",
                           (dumps(out), pid, f"scene:{n}:{key}"))
    rt.event("scene_restored", f"Escena {n}: restaurada la versión {version}", scene=n, agent="director")
    _reopen(ctx, pid, n, False, False)
    return {"scene": n, "restored": version}


def versions(ctx, pid: str, n: int) -> list[dict]:
    rt = Runtime(ctx, pid)
    return [{"v": x["v"], "reason": x["reason"], "at": x["at"], "narration": x["scene"]["narration"][:200],
             "previews": (x.get("render") or {}).get("previews")} for x in (rt.state().get("scene_versions") or {}).get(str(n), [])]
