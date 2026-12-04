"""Production orchestrator: persistent dependency graph executed in parallel
through the job queue.

Graph:
  director → research → script → retention → storyboard → qc_review
  qc_review ⇒ expands per scene:  scene:N:narration ┐
                                  scene:N:visuals   ┴→ scene:N:render
              and                 music (sound design, parallel with scenes)
  all scene renders + music → assemble → delivery
Narration, asset acquisition/generation/animation and music run concurrently
across workers. Each task is retried a limited number of times; blocked tasks
(credentials, rights, budget) pause the production until the user resolves
them; `resume()` continues from where it stopped (finished tasks are kept).
"""
from __future__ import annotations

import traceback

from ..db import dumps, loads, new_id, now_iso
from ..planner import costs
from ..planner.interpret import parse_request
from . import workers
from .runtime import AGENT_LABELS, BlockerError, Runtime, availability, build_providers
from ..credentials import Credentials

TASK_FUNCS = {
    "director": workers.director, "research": workers.researcher, "script": workers.scriptwriter,
    "retention": workers.retention, "storyboard": workers.cinematographer, "qc_review": workers.qc_review,
    "narration": workers.narrator, "visuals": workers.assets, "render": workers.editor, "music": workers.sound,
    "assemble": workers.assemble, "delivery": workers.delivery,
}
AGENT_OF = {"director": "director", "research": "researcher", "script": "scriptwriter", "retention": "retention",
            "storyboard": "cinematographer", "qc_review": "qc", "narration": "narrator", "visuals": "assets",
            "render": "editor", "music": "sound", "assemble": "editor", "delivery": "delivery"}
OPTIONAL = {"music"}
MAX_TASK_ATTEMPTS = 2


def _kind(key: str) -> str:
    return key.split(":")[-1]


def add_task(ctx, pid: str, key: str, deps: list[str], scene: int | None = None, inp: dict | None = None) -> None:
    if ctx.db.one("SELECT 1 FROM production_tasks WHERE production_id=? AND key=?", (pid, key)):
        return
    ctx.db.insert("production_tasks", {
        "id": new_id("pt_"), "production_id": pid, "key": key, "agent": AGENT_OF[_kind(key)], "scene": scene,
        "deps_json": dumps(deps), "status": "pending", "input_json": dumps(inp or {}), "output_json": "{}", "cache_key": None,
        "attempts": 0, "job_id": None, "error": None, "cost_usd": 0, "started_at": None, "finished_at": None})


def estimate(command: str, settings: dict, avail: dict) -> dict:
    req = parse_request(command)
    dur = req.duration_s if not any("duración" in w for w in req.warnings) else 810
    words = dur / 60 * workers.WPM_ES
    p = costs.prices()
    llm = (costs.llm_cost("sonnet", 120_000, 50_000) + costs.llm_cost("opus", 30_000 + int(words * 1.6) * 2, int(words * 1.6) * 2))
    tts_key = "elevenlabs_per_1k_chars" if "elevenlabs" in avail["tts"] else "tts_per_1k_chars"
    tts = words * 6.2 / 1000 * p[tts_key]
    shots = max(4, int(dur / 6))
    gen = (shots * 0.2 * 0.19) if "image" in avail["generators"] else 0
    video = (min(8, shots * 0.06) * 5 * p["video_gen_per_second"]) if "video" in avail["generators"] else 0
    render = costs.estimate_render(dur, settings.get("resolution", "4k"), int(settings.get("fps", 24)))
    render.pop("_detail")
    lines = {"llm": round(llm, 3), "tts": round(tts, 3), "image_gen": round(gen, 3), "video_gen": round(video, 3),
             "vision_embeddings": round(shots * 0.012, 3) if avail.get("openai_services") else 0,
             "render": round(sum(render.values()) * 2, 3)}
    return {"duration_s": dur, "lines": lines, "total": round(sum(lines.values()), 3), "currency": "USD",
            "monthly_budget_usd": round(costs.monthly_budget_usd(), 2), "default_budget_usd": costs.default_production_budget_usd()}


def preflight(ctx, owner_id: str) -> tuple[list[dict], dict]:
    creds = Credentials(ctx.db, ctx.secrets, owner_id)
    avail = availability(creds, build_providers(creds))
    blockers = []
    if not avail["llm"]:
        blockers.append({"kind": "credentials", "provider": "anthropic",
                         "message": "Falta la clave de Claude (ANTHROPIC_API_KEY): la necesitan Director, Investigador, Guionista, "
                                    "Director cinematográfico, Retención y Control de calidad."})
    if not avail["tts"]:
        blockers.append({"kind": "credentials", "provider": "elevenlabs",
                         "message": "Falta un proveedor de narración: ELEVENLABS_API_KEY (recomendado, marcas de tiempo precisas) u OPENAI_API_KEY."})
    return blockers, avail


def create_production(ctx, owner_id: str, project_id: str, command: str, *, budget_usd: float | None = None,
                      mode: str = "autonomous", overrides: dict | None = None, voice: dict | None = None) -> str:
    pid = new_id("prd_")
    now = now_iso()
    from .. import budget as bmod
    st = bmod.get_settings(ctx, owner_id)
    budget = float(budget_usd if budget_usd is not None else st["per_production_eur"] * st["eur_usd"])
    budget = min(budget, st["per_production_eur"] * st["eur_usd"]) if budget_usd is None else budget
    spec = {"overrides": overrides or {}, "voice": voice or {}}
    ctx.db.insert("productions", {"id": pid, "project_id": project_id, "owner_id": owner_id, "command": command,
                                  "status": "planning", "mode": mode, "spec_json": dumps(spec), "state_json": dumps({"notes": []}),
                                  "budget_usd": budget, "blocker_json": None, "output_asset_id": None, "quality_json": "{}",
                                  "created_at": now, "updated_at": now, "finished_at": None})
    chain = ["director", "research", "script", "retention", "storyboard", "qc_review"]
    for i, k in enumerate(chain):
        add_task(ctx, pid, k, [chain[i - 1]] if i else [])
    blockers, avail = preflight(ctx, owner_id)
    est = estimate(command, {**{"resolution": "4k", "fps": 24}, **(overrides or {})}, avail)
    ctx.db.execute("UPDATE productions SET state_json=json_set(state_json,'$.estimate',json(?)) WHERE id=?", (dumps(est), pid))
    if blockers:
        _block(ctx, pid, blockers)
    elif est["total"] > budget:
        _block(ctx, pid, [{"kind": "budget", "message": f"Coste estimado {est['total']:.2f} USD > presupuesto {budget:.2f} USD. "
                                                        "Autoriza un presupuesto mayor para continuar.", "estimate": est["total"]}])
    else:
        ctx.db.execute("UPDATE productions SET status='running' WHERE id=?", (pid,))
        advance(ctx, pid)
    return pid


def _block(ctx, pid: str, blockers: list[dict]) -> None:
    ctx.db.execute("UPDATE productions SET status='needs_input', blocker_json=?, updated_at=? WHERE id=?",
                   (dumps(blockers), now_iso(), pid))
    p = ctx.db.one("SELECT owner_id FROM productions WHERE id=?", (pid,))
    ctx.db.notify(p["owner_id"], "production_blocked", "La producción necesita tu intervención",
                  blockers[0]["message"][:400], link=f"/#/production/{pid}")


def expand_scenes(rt: Runtime, scenes: list[dict]) -> None:
    ctx, pid = rt.ctx, rt.pid
    renders = []
    for s in scenes:
        n = s["scene"]
        add_task(ctx, pid, f"scene:{n}:narration", ["qc_review"], n)
        add_task(ctx, pid, f"scene:{n}:visuals", ["qc_review"], n)
        add_task(ctx, pid, f"scene:{n}:render", [f"scene:{n}:narration", f"scene:{n}:visuals"], n)
        renders.append(f"scene:{n}:render")
    add_task(ctx, pid, "music", ["qc_review"])
    add_task(ctx, pid, "assemble", renders + ["music"])
    add_task(ctx, pid, "delivery", ["assemble"])


def reopen_scenes(rt: Runtime, scenes: list[int]) -> None:
    """Targeted correction: redo visuals+render of given scenes, then re-assemble and re-deliver."""
    for n in scenes:
        bad = {s.get("library_id") for s in rt.task_output(f"scene:{n}:visuals").get("shots", []) if s.get("library_id")}
        rt.ctx.db.execute("UPDATE production_tasks SET status='pending', input_json=?, attempts=0 WHERE production_id=? AND key=?",
                          (dumps({"exclude": sorted(bad)}), rt.pid, f"scene:{n}:visuals"))
        rt.ctx.db.execute("UPDATE production_tasks SET status='pending', attempts=0 WHERE production_id=? AND key=?",
                          (rt.pid, f"scene:{n}:render"))
    rt.ctx.db.execute("UPDATE production_tasks SET status='pending', attempts=0 WHERE production_id=? AND key IN ('assemble','delivery')",
                      (rt.pid,))


def regenerate_scene(ctx, pid: str, scene: int, what: str) -> None:
    """Regenerate one fragment (narration and/or visuals) and re-assemble — never the whole video."""
    rt = Runtime(ctx, pid)
    keys = []
    if what in ("narration", "all"):
        ctx.db.execute("UPDATE production_tasks SET status='pending', attempts=0, input_json=? WHERE production_id=? AND key=?",
                       (dumps({"force": True}), pid, f"scene:{scene}:narration"))
        keys.append("narration")
    if what in ("visuals", "all"):
        bad = {s.get("library_id") for s in rt.task_output(f"scene:{scene}:visuals").get("shots", []) if s.get("library_id")}
        ctx.db.execute("UPDATE production_tasks SET status='pending', attempts=0, input_json=? WHERE production_id=? AND key=?",
                       (dumps({"exclude": sorted(bad)}), pid, f"scene:{scene}:visuals"))
        keys.append("visuals")
    ctx.db.execute("UPDATE production_tasks SET status='pending', attempts=0 WHERE production_id=? AND key IN (?, 'assemble', 'delivery')",
                   (pid, f"scene:{scene}:render"))
    ctx.db.execute("UPDATE productions SET status='running', finished_at=NULL, updated_at=? WHERE id=?", (now_iso(), pid))
    rt.note("regen", f"Regeneración solicitada: escena {scene} ({', '.join(keys)})", scene)
    advance(ctx, pid)


def advance(ctx, pid: str) -> None:
    prod = ctx.db.one("SELECT status, owner_id, project_id FROM productions WHERE id=?", (pid,))
    if not prod or prod["status"] not in ("running", "assembling"):
        return
    tasks = ctx.db.all("SELECT * FROM production_tasks WHERE production_id=?", (pid,))
    status = {t["key"]: t["status"] for t in tasks}
    if tasks and all(s in ("done", "skipped") for s in status.values()):
        if status.get("delivery") == "done":
            ctx.db.execute("UPDATE productions SET status='completed', finished_at=?, updated_at=? WHERE id=?",
                           (now_iso(), now_iso(), pid))
            ctx.db.notify(prod["owner_id"], "production_done", "Documental terminado",
                          "Tu producción está lista para ver y descargar.", link=f"/#/production/{pid}")
        return
    for t in tasks:
        if t["status"] != "pending":
            continue
        deps = loads(t["deps_json"], [])
        if all(status.get(d) in ("done", "skipped") for d in deps):
            n = ctx.db.execute("UPDATE production_tasks SET status='queued' WHERE id=? AND status='pending'", (t["id"],))
            if n:
                prio = 8 if t["key"] in ("director", "research", "script", "retention", "storyboard", "qc_review") else 6
                jid = ctx.queue.enqueue("agent_task", {"task_id": t["id"]}, project_id=prod["project_id"], owner_id=prod["owner_id"],
                                        priority=prio, max_attempts=MAX_TASK_ATTEMPTS)
                ctx.db.execute("UPDATE production_tasks SET job_id=? WHERE id=?", (jid, t["id"]))
    if status.get("assemble") in ("queued", "running"):
        ctx.db.execute("UPDATE productions SET status='assembling' WHERE id=? AND status='running'", (pid,))


def run_task(ctx, job: dict, hb) -> dict:
    """Job handler for 'agent_task'."""
    t = ctx.db.one("SELECT * FROM production_tasks WHERE id=?", (job["payload"]["task_id"],))
    if not t:
        return {"skipped": "task deleted"}
    prod = ctx.db.one("SELECT status FROM productions WHERE id=?", (t["production_id"],))
    if prod["status"] not in ("running", "assembling"):
        ctx.db.execute("UPDATE production_tasks SET status='pending' WHERE id=? AND status IN ('queued','running')", (t["id"],))
        return {"skipped": f"producción {prod['status']}"}
    ctx.db.execute("UPDATE production_tasks SET status='running', started_at=?, attempts=attempts+1, error=NULL WHERE id=?",
                   (now_iso(), t["id"]))
    rt = Runtime(ctx, t["production_id"])
    task = {**t, "input": loads(t["input_json"]), "attempts": t["attempts"] + 1}
    fn = TASK_FUNCS[_kind(t["key"])]
    try:
        out = fn(rt, task, hb)
    except BlockerError as e:
        ctx.db.execute("UPDATE production_tasks SET status='blocked', error=? WHERE id=?", (e.message, t["id"]))
        _block(ctx, t["production_id"], [{"kind": e.kind, "message": e.message, "task": t["key"], **e.detail}])
        return {"blocked": e.message}
    except Exception as e:  # noqa: BLE001
        from ..providers.check import redact
        msg = redact(f"{type(e).__name__}: {e}")
        final = job["attempts"] >= job["max_attempts"]
        ctx.db.execute("UPDATE production_tasks SET status=?, error=? WHERE id=?",
                       ("failed" if final else "queued", msg[:3000], t["id"]))
        if final:
            if _kind(t["key"]) in OPTIONAL:
                ctx.db.execute("UPDATE production_tasks SET status='skipped' WHERE id=?", (t["id"],))
                rt.note("skipped", f"{AGENT_LABELS.get(t['agent'], t['agent'])}: {msg[:200]} (tarea opcional omitida)")
                advance(ctx, t["production_id"])
                return {"skipped": msg}
            ctx.db.execute("UPDATE productions SET status='failed', blocker_json=?, updated_at=? WHERE id=?",
                           (dumps([{"kind": "error", "task": t["key"], "message": msg[:800]}]), now_iso(), t["production_id"]))
            p = ctx.db.one("SELECT owner_id FROM productions WHERE id=?", (t["production_id"],))
            ctx.db.notify(p["owner_id"], "production_failed", f"Fallo en {t['key']}", msg[:400], link=f"/#/production/{t['production_id']}")
            traceback.print_exc()
            return {"failed": msg}
        raise
    if "requeued" in (out or {}):
        ctx.db.execute("UPDATE production_tasks SET status='pending', output_json=? WHERE id=?", (dumps(out), t["id"]))
    else:
        ctx.db.execute("UPDATE production_tasks SET status='done', output_json=?, finished_at=? WHERE id=?",
                       (dumps(out), now_iso(), t["id"]))
    advance(ctx, t["production_id"])
    return {"task": t["key"]}


def resume(ctx, pid: str) -> list[dict]:
    prod = ctx.db.one("SELECT * FROM productions WHERE id=?", (pid,))
    blockers, _ = preflight(ctx, prod["owner_id"])
    if blockers:
        _block(ctx, pid, blockers)
        return blockers
    ctx.db.execute("UPDATE production_tasks SET status='pending', attempts=0, error=NULL WHERE production_id=? "
                   "AND status IN ('blocked','failed','cancelled','queued','running')", (pid,))
    ctx.db.execute("UPDATE productions SET status='running', blocker_json=NULL, updated_at=? WHERE id=?", (now_iso(), pid))
    advance(ctx, pid)
    return []


def cancel(ctx, pid: str) -> None:
    ctx.db.execute("UPDATE productions SET status='cancelled', updated_at=? WHERE id=?", (now_iso(), pid))
    for t in ctx.db.all("SELECT job_id FROM production_tasks WHERE production_id=? AND status IN ('queued','running')", (pid,)):
        if t["job_id"]:
            ctx.queue.cancel(t["job_id"])
    ctx.db.execute("UPDATE production_tasks SET status='cancelled' WHERE production_id=? AND status IN ('queued','running','pending')", (pid,))


def overview(ctx, pid: str) -> dict:
    prod = ctx.db.one("SELECT * FROM productions WHERE id=?", (pid,))
    tasks = ctx.db.all("SELECT id, key, agent, scene, status, attempts, error, cost_usd, started_at, finished_at, job_id "
                       "FROM production_tasks WHERE production_id=? ORDER BY rowid", (pid,))
    jids = [t["job_id"] for t in tasks if t["job_id"]]
    jobs = {}
    if jids:
        marks = ",".join("?" * len(jids))
        jobs = {j["id"]: j for j in ctx.db.all(f"SELECT id, progress, stage FROM jobs WHERE id IN ({marks})", tuple(jids))}
    for t in tasks:
        j = jobs.get(t["job_id"])
        t["progress"] = 1.0 if t["status"] == "done" else (j["progress"] if j and t["status"] == "running" else 0.0)
        t["stage"] = j["stage"] if j and t["status"] == "running" else ""
    agents = {}
    for t in tasks:
        a = agents.setdefault(t["agent"], {"agent": t["agent"], "label": AGENT_LABELS.get(t["agent"], t["agent"]),
                                           "total": 0, "done": 0, "running": 0, "failed": 0, "blocked": 0, "cost_usd": 0.0, "stage": ""})
        a["total"] += 1
        a["cost_usd"] += t["cost_usd"]
        if t["status"] in ("done", "skipped"):
            a["done"] += 1
        elif t["status"] == "running":
            a["running"] += 1
            a["stage"] = t["stage"] or a["stage"]
        elif t["status"] == "failed":
            a["failed"] += 1
        elif t["status"] == "blocked":
            a["blocked"] += 1
    weights = {"render": 3, "visuals": 2, "narration": 1, "assemble": 6, "delivery": 1}
    tot = sum(weights.get(_kind(t["key"]), 1) for t in tasks) or 1
    prog = sum(weights.get(_kind(t["key"]), 1) * t["progress"] for t in tasks) / tot
    # ETA from elapsed time and progress
    from datetime import datetime
    eta = None
    if prod["status"] in ("running", "assembling") and prog > 0.03:
        el = (datetime.fromisoformat(now_iso()) - datetime.fromisoformat(prod["created_at"])).total_seconds()
        eta = round(el * (1 - prog) / prog)
    costs_rows = ctx.db.all("SELECT agent, provider, category, scene, SUM(amount_usd) s, SUM(tokens_in) ti, SUM(tokens_out) tout "
                            "FROM cost_entries WHERE production_id=? GROUP BY agent, provider, category, scene", (pid,))
    state = loads(prod["state_json"])
    qc = ctx.db.one("SELECT output_json FROM production_tasks WHERE production_id=? AND key='qc_review'", (pid,))
    scenes = loads(qc["output_json"]).get("scenes", []) if qc else []
    st_by_key = {t["key"]: t for t in tasks}
    scene_view = []
    for s in scenes:
        n = s["scene"]
        scene_view.append({"scene": n, "seq_title": s["seq_title"], "narration": s["narration"],
                           "shots": [{"visual_type": x["visual_type"], "description": x.get("description", "")} for x in s["shots"]],
                           "status": {k: st_by_key.get(f"scene:{n}:{k}", {}).get("status") for k in ("narration", "visuals", "render")},
                           "cost_usd": round(sum(r["s"] for r in costs_rows if r["scene"] == n), 4)})
    return {
        "production": {k: prod[k] for k in ("id", "project_id", "command", "status", "mode", "budget_usd", "output_asset_id",
                                            "created_at", "updated_at", "finished_at")},
        "spec": loads(prod["spec_json"]), "blockers": loads(prod["blocker_json"], []) if prod["blocker_json"] else [],
        "estimate": state.get("estimate"), "notes": state.get("notes", []), "quality": loads(prod["quality_json"]),
        "progress": round(prog, 4), "eta_s": eta, "tasks": tasks, "agents": list(agents.values()), "scenes": scene_view,
        "costs": {"spent_usd": round(sum(r["s"] for r in costs_rows), 4),
                  "tokens_in": sum(r["ti"] or 0 for r in costs_rows), "tokens_out": sum(r["tout"] or 0 for r in costs_rows),
                  "by_agent": _group(costs_rows, "agent"), "by_provider": _group(costs_rows, "provider"),
                  "by_scene": {str(k): v for k, v in _group(costs_rows, "scene").items() if k is not None},
                  "savings_usd": round(sum((state.get("savings") or {}).values()), 4)},
        "delivery": _delivery(ctx, pid),
    }


def _group(rows, key):
    out = {}
    for r in rows:
        out[r[key]] = round(out.get(r[key], 0) + (r["s"] or 0), 5)
    return out


def _delivery(ctx, pid):
    r = ctx.db.one("SELECT output_json FROM production_tasks WHERE production_id=? AND key='delivery' AND status='done'", (pid,))
    if not r:
        return None
    d = loads(r["output_json"])
    return {"files": d.get("files"), "metadata": d.get("metadata")}
