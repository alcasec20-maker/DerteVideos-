"""DerteVideos Production Director — the user's Anthropic Managed Agent (configured in Claude Console),
connected to the platform through custom tools executed here (never inside Anthropic's sandbox).

* One Managed Agents session per production (conversation history kept across milestones).
* The agent resource is never modified: DerteVideos tools are added per session (agent_with_overrides).
* Milestone turns: commercial approval, blocks/failures, final delivery review, and user messages.
* Tools give it real control within the rules: read state, search the library, plan/apply scene changes
  within budget, retry tasks, render 3D shots with Blender, inspect media with FFmpeg, check providers,
  and write notes for the user. It can NEVER approve the market analysis or the art direction for the user.
* Spend is real: the session has a hard list-cost budget and its cost is recorded in the production ledger.
"""
from __future__ import annotations

import json
import os
import time

from ..credentials import Credentials
from ..db import dumps, loads, now_iso
from ..providers import managed_agents as ma
from .runtime import Runtime

AGENT = "director_agent"
DEFAULT_ENV_NAMES = ("dertevideos-production-env", "dertevideos-director")
TURN_TIMEOUT_S = 30 * 60
MAX_AUTO_TURNS = 12

TOOLS = [
    {"type": "custom", "name": "dv_production_status",
     "description": "Estado real de la producción en DerteVideos: fase, tareas por estado, bloqueos, escenas, costes y "
                    "presupuesto restante, resultado del análisis de mercado y estado de la dirección artística. Úsala al empezar "
                    "cada turno y antes de decidir cualquier acción. No modifica nada.",
     "input_schema": {"type": "object", "properties": {}, "required": []}},
    {"type": "custom", "name": "dv_read",
     "description": "Lee un documento de la producción: market_report (inteligencia de mercado), strategy, research (dossier), "
                    "script (guion), storyboard (planos), visual_bible, quality (informe de calidad final), notes. Devuelve JSON resumido.",
     "input_schema": {"type": "object", "properties": {"what": {"type": "string", "enum": [
         "market_report", "strategy", "research", "script", "storyboard", "visual_bible", "quality", "notes"]}}, "required": ["what"]}},
    {"type": "custom", "name": "dv_library_search",
     "description": "Busca recursos reutilizables en la biblioteca del usuario (vídeos, imágenes, música, modelos 3D, texturas, "
                    "animaciones) por significado. Úsala antes de proponer generar algo nuevo: reutilizar es gratis.",
     "input_schema": {"type": "object", "properties": {"query": {"type": "string"}, "kind": {"type": "string", "enum": [
         "", "video", "image", "music", "sfx", "model3d", "texture", "animation", "map"]}}, "required": ["query"]}},
    {"type": "custom", "name": "dv_scene_change",
     "description": "Analiza (apply=false) o aplica (apply=true) un cambio creativo en lenguaje natural sobre una escena ya planificada: "
                    "devuelve qué se regenerará y su coste estimado. Solo se aplica si el coste cabe en el presupuesto restante y en el "
                    "límite por cambio del director; si no, devuelve que requiere aprobación del usuario. Conserva la versión anterior.",
     "input_schema": {"type": "object", "properties": {"scene": {"type": "integer"}, "instruction": {"type": "string"},
                                                       "apply": {"type": "boolean"}}, "required": ["scene", "instruction", "apply"]}},
    {"type": "custom", "name": "dv_retry",
     "description": "Reanuda la producción tras un bloqueo o fallo ya resuelto (p. ej. clave configurada). Continúa desde la última "
                    "tarea completada sin repetir trabajo ni gasto. No sirve para saltarse aprobaciones del usuario.",
     "input_schema": {"type": "object", "properties": {"reason": {"type": "string"}}, "required": ["reason"]}},
    {"type": "custom", "name": "dv_render_3d",
     "description": "Crea y renderiza con Blender (local, sin coste de API) un plano 3D a partir de una descripción en lenguaje natural: "
                    "escenarios, reconstrucciones, objetos, mapas en relieve, personajes estilizados, movimientos de cámara e iluminación. "
                    "Genera boceto, render, vídeo MP4 y guarda .blend/.glb en la biblioteca. Tarda minutos; duración máxima 8 s.",
     "input_schema": {"type": "object", "properties": {"brief": {"type": "string"}, "seconds": {"type": "number"},
                                                       "scene": {"type": "integer"}}, "required": ["brief", "seconds", "scene"]}},
    {"type": "custom", "name": "dv_media_probe",
     "description": "Inspecciona con FFprobe un vídeo de la producción (final o segmento de escena): resolución, duración, fps, "
                    "audio; y para el final el informe de control de calidad (loudness, negros, congelados).",
     "input_schema": {"type": "object", "properties": {"target": {"type": "string", "enum": ["final", "scene"]},
                                                       "scene": {"type": "integer"}}, "required": ["target", "scene"]}},
    {"type": "custom", "name": "dv_providers",
     "description": "Estado real de los proveedores (configurado, origen de la clave, última comprobación) y de Blender/FFmpeg. "
                    "Nunca devuelve claves.",
     "input_schema": {"type": "object", "properties": {}, "required": []}},
    {"type": "custom", "name": "dv_note",
     "description": "Escribe una nota visible para el usuario en el Live Studio (recomendación, advertencia o resumen). "
                    "Úsala para comunicar decisiones, incidencias y el informe final.",
     "input_schema": {"type": "object", "properties": {"kind": {"type": "string", "enum": ["info", "warning", "recommendation", "report"]},
                                                       "message": {"type": "string"}}, "required": ["kind", "message"]}},
]

CONTEXT = """[DerteVideos · contexto de integración]
Actúas dentro de la plataforma DerteVideos. La plataforma ya ejecuta el flujo con agentes especializados (inteligencia
de mercado, dirección artística, investigación, guion, storyboard, narración, recursos, Blender, montaje con FFmpeg, QC).
Tú supervisas y diriges mediante las herramientas dv_*; tu entorno de sandbox NO tiene acceso a los archivos ni al
servidor de DerteVideos. Las aprobaciones de mercado y de estilo visual son exclusivamente del usuario: nunca afirmes
haberlas dado. No inventes estados ni resultados: consulta dv_production_status. Respeta el presupuesto.
Comunica al usuario con dv_note. Sé conciso."""


# ---------------------------------------------------------------- settings
def _setting(ctx, uid: str, key: str):
    r = ctx.db.one("SELECT value FROM app_settings WHERE user_id=? AND key=?", (uid, key))
    return loads(r["value"]) if r else None


def _put(ctx, uid: str, key: str, value) -> None:
    ctx.db.execute("INSERT INTO app_settings(user_id, key, value, updated_at) VALUES (?,?,?,?) ON CONFLICT(user_id, key) "
                   "DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at", (uid, key, dumps(value), now_iso()))


def get_settings(ctx, uid: str) -> dict:
    agent_id = _setting(ctx, uid, "director.agent_id") or os.environ.get("ANTHROPIC_AGENT_ID", "").strip()
    enabled = _setting(ctx, uid, "director.enabled")
    return {"agent_id": agent_id or "", "agent_id_source": "ajustes" if _setting(ctx, uid, "director.agent_id") else
            ("variable de entorno ANTHROPIC_AGENT_ID" if agent_id else None),
            "enabled": bool(agent_id) if enabled is None else bool(enabled),
            "environment_id": _setting(ctx, uid, "director.environment_id") or os.environ.get("ANTHROPIC_ENVIRONMENT_ID", "").strip() or None,
            "session_budget_usd": float(_setting(ctx, uid, "director.session_budget_usd") or 3.0),
            "max_change_usd": float(_setting(ctx, uid, "director.max_change_usd") or 1.5),
            "agent": _setting(ctx, uid, "director.agent_info")}


def save_settings(ctx, uid: str, d: dict) -> dict:
    if "agent_id" in d:
        aid = (d.get("agent_id") or "").strip()
        if aid and not (aid.startswith("agent_") and 10 < len(aid) < 80):
            raise ValueError("El ID del agente debe empezar por agent_ (Claude Console → Agents)")
        _put(ctx, uid, "director.agent_id", aid)
        _put(ctx, uid, "director.agent_info", None)
    if "enabled" in d:
        _put(ctx, uid, "director.enabled", bool(d["enabled"]))
    if "environment_id" in d:
        e = (d.get("environment_id") or "").strip()
        if e and not e.startswith("env_"):
            raise ValueError("El ID del entorno debe empezar por env_")
        _put(ctx, uid, "director.environment_id", e or None)
    for k, lo, hi in (("session_budget_usd", 0.2, 50), ("max_change_usd", 0, 20)):
        if k in d:
            v = float(d[k])
            if not lo <= v <= hi:
                raise ValueError(f"{k} fuera de rango ({lo}–{hi})")
            _put(ctx, uid, f"director.{k}", v)
    return get_settings(ctx, uid)


def verify(ctx, uid: str) -> dict:
    """Real check against the API: the agent exists, its model, and the environment to use."""
    st = get_settings(ctx, uid)
    key = Credentials(ctx.db, ctx.secrets, uid).get("anthropic")
    if not key:
        return {"ok": False, "status": "not_configured", "error": "Falta la clave de Claude (ANTHROPIC_API_KEY)"}
    if not st["agent_id"]:
        return {"ok": False, "status": "not_configured", "error": "Falta el ID del agente director"}
    api = ma.client(key)
    try:
        ag = api.get_agent(st["agent_id"])
        env = ensure_environment(ctx, uid, api)
    except ma.AgentAPIError as e:
        return {"ok": False, "status": "invalid_key" if e.status in (401, 403) else "not_found" if e.status == 404 else "error",
                "error": str(e)}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "status": "connection_error", "error": f"{type(e).__name__}: {str(e)[:200]}"}
    info = {"name": ag.get("name"), "model": (ag.get("model") or {}).get("id"), "version": ag.get("version"),
            "archived": bool(ag.get("archived_at")), "environment_id": env, "checked_at": now_iso()}
    _put(ctx, uid, "director.agent_info", info)
    return {"ok": not info["archived"], "status": "ok" if not info["archived"] else "archived", **info}


def ensure_environment(ctx, uid: str, api) -> str:
    st = get_settings(ctx, uid)
    if st["environment_id"]:
        return st["environment_id"]
    envs = [e for e in api.list_environments() if not e.get("archived_at")]
    env = next((e for n in DEFAULT_ENV_NAMES for e in envs if e.get("name") == n), None)
    if not env:
        env = api.create_environment("dertevideos-director", "DerteVideos Production Director")
    _put(ctx, uid, "director.environment_id", env["id"])
    return env["id"]


# ---------------------------------------------------------------- triggers
def maybe_turn(ctx, pid: str, milestone: str, text: str) -> str | None:
    """Queue a director turn if the director is configured. Never blocks or fails the production."""
    p = ctx.db.one("SELECT owner_id, project_id FROM productions WHERE id=?", (pid,))
    if not p:
        return None
    st = get_settings(ctx, p["owner_id"])
    if not (st["enabled"] and st["agent_id"] and Credentials(ctx.db, ctx.secrets, p["owner_id"]).get("anthropic")):
        return None
    dup = ctx.db.one("SELECT id FROM jobs WHERE type='director_turn' AND status='queued' AND json_extract(payload_json,'$.production_id')=? "
                     "AND json_extract(payload_json,'$.milestone')=?", (pid, milestone))
    if dup:
        return dup["id"]
    if milestone != "usuario":
        busy = ctx.db.one("SELECT 1 FROM jobs WHERE type='director_turn' AND status='running' "
                          "AND json_extract(payload_json,'$.production_id')=?", (pid,))
        if busy:
            return None                     # the director itself caused this event: no self-triggered loops
        auto = ctx.db.one("SELECT COUNT(*) n FROM jobs WHERE type='director_turn' AND json_extract(payload_json,'$.production_id')=? "
                          "AND json_extract(payload_json,'$.milestone')!='usuario'", (pid,))["n"]
        if auto >= MAX_AUTO_TURNS:
            return None
    return ctx.queue.enqueue("director_turn", {"production_id": pid, "milestone": milestone, "text": text[:6000]},
                             project_id=p["project_id"], owner_id=p["owner_id"], priority=4, max_attempts=2)


# ---------------------------------------------------------------- tool execution
def _status(ctx, pid: str) -> dict:
    from . import orchestrator
    o = orchestrator.overview(ctx, pid)
    by = {}
    for t in o["tasks"]:
        by.setdefault(t["status"], []).append(t["key"])
    m = o.get("market") or {}
    return {"production": {k: o["production"][k] for k in ("status", "command", "budget_usd")},
            "title": (o["spec"].get("director") or {}).get("title"), "progress": o["progress"],
            "tasks": {k: (v if len(v) <= 12 else v[:12] + [f"… +{len(v) - 12}"]) for k, v in by.items()},
            "blockers": o["blockers"], "spent_usd": o["costs"]["spent_usd"],
            "remaining_usd": round(o["production"]["budget_usd"] - o["costs"]["spent_usd"], 3),
            "market": {k: m.get(k) for k in ("status", "score", "recommendation")},
            "art": {k: (o.get("art") or {}).get(k) for k in ("status", "round")},
            "scenes": [{"scene": s["scene"], "stage": s["stage"], "duration": s["duration"], "title": s["seq_title"]} for s in o["scenes"]],
            "recent_notes": [n["message"] for n in o.get("notes", [])[-8:]]}


def _read(rt: Runtime, what: str) -> dict:
    if what in ("market_report", "strategy"):
        a = rt.ctx.db.one("SELECT report_json FROM market_analyses WHERE production_id=? ORDER BY created_at DESC LIMIT 1", (rt.pid,))
        rep = loads(a["report_json"]) if a else {}
        return rep.get("strategy", {}) if what == "strategy" else {k: rep.get(k) for k in (
            "topic", "score", "uncertainty", "economics", "analysis", "sources")}
    if what == "research":
        return {k: rt.task_output("research").get(k) for k in ("summary", "facts", "timeline")}
    if what == "script":
        return rt.task_output("retention").get("script") or rt.task_output("script")
    if what == "storyboard":
        return rt.task_output("storyboard")
    if what == "visual_bible":
        return rt.spec.get("visual_bible") or {}
    if what == "quality":
        return loads(rt.ctx.db.one("SELECT quality_json FROM productions WHERE id=?", (rt.pid,))["quality_json"])
    if what == "notes":
        return {"notes": rt.state().get("notes", [])[-30:]}
    return {"error": f"documento desconocido: {what}"}


def run_tool(ctx, pid: str, name: str, inp: dict, hb) -> dict:
    from .. import library
    from . import creative, orchestrator
    rt = Runtime(ctx, pid)
    st = get_settings(ctx, rt.owner)
    if name == "dv_production_status":
        return _status(ctx, pid)
    if name == "dv_read":
        return _read(rt, inp.get("what", ""))
    if name == "dv_library_search":
        hits = library.search(ctx, rt.owner, str(inp.get("query", ""))[:300], kinds=[inp["kind"]] if inp.get("kind") else None, limit=10)
        return {"results": [{"id": h["id"], "kind": h["kind"], "description": (h["description"] or h["filename"])[:160],
                             "provider": h["provider"], "license": h["license"], "resolution": f"{h['width']}x{h['height']}" if h["width"] else None,
                             "score": h["score"]} for h in hits]}
    if name == "dv_scene_change":
        p = creative.plan(ctx, pid, int(inp["scene"]), str(inp["instruction"])[:1500])
        remaining = rt.budget - rt.spent()
        if not inp.get("apply"):
            return {"plan": p, "remaining_budget_usd": round(remaining, 3)}
        if p["estimate_usd"] > min(remaining, st["max_change_usd"]):
            return {"applied": False, "requires_user_approval": True, "plan": p,
                    "reason": f"coste estimado {p['estimate_usd']:.2f} USD > límite del director ({st['max_change_usd']:.2f}) o presupuesto restante"}
        res = creative.apply(ctx, pid, p["plan_id"])
        rt.note("director", f"Director: cambio aplicado en la escena {inp['scene']}: {p['understood']}", int(inp["scene"]))
        return {"applied": True, "result": res}
    if name == "dv_retry":
        prod = ctx.db.one("SELECT status FROM productions WHERE id=?", (pid,))
        if prod["status"] not in ("needs_input", "failed"):
            return {"ok": False, "reason": f"la producción está «{prod['status']}», no bloqueada"}
        blockers = orchestrator.resume(ctx, pid)
        return {"ok": not blockers, "blockers": blockers}
    if name == "dv_render_3d":
        from ..media.blender import engine, spec as bspec
        from . import animator3d
        if not engine.available():
            return {"ok": False, "error": "Blender no está instalado en este worker"}
        try:
            r = animator3d.render_shot(rt, str(inp["brief"])[:2000], scene=int(inp.get("scene") or 0) or None, k=90,
                                       seconds=min(8.0, max(1.0, float(inp.get("seconds") or 4))), task_id=None, hb=hb, agent="animator")
        except (engine.BlenderError, bspec.SpecError) as e:
            return {"ok": False, "error": str(e)[:400]}
        return {"ok": True, "library_id": r["library_id"], "resolution": f"{r['width']}x{r['height']}", "note": r["note"],
                "blend_asset": r.get("blend_asset"), "glb_asset": r.get("glb_asset")}
    if name == "dv_media_probe":
        from ..media import probe as probe_mod
        from pathlib import Path
        if inp.get("target") == "final":
            q = loads(ctx.db.one("SELECT quality_json FROM productions WHERE id=?", (pid,))["quality_json"])
            a = rt.task_output("assemble")
            path = a.get("path")
            info = probe_mod.probe(Path(path), ctx.settings.ffprobe_bin) if path and Path(path).is_file() else None
            return {"probe": info.__dict__ if info else None, "qc": q.get("final_qc"), "label": q.get("label")}
        out = rt.task_output(f"scene:{int(inp.get('scene') or 0)}:render")
        path = out.get("path")
        info = probe_mod.probe(Path(path), ctx.settings.ffprobe_bin) if path and Path(path).is_file() else None
        return {"probe": info.__dict__ if info else None, "qc": out.get("qc")}
    if name == "dv_providers":
        from ..api.productions import _provider_list
        return {"providers": [{k: p.get(k) for k in ("id", "label", "configured", "source", "stored_unreadable", "check")}
                              for p in _provider_list(ctx, rt.owner)]}
    if name == "dv_note":
        msg = str(inp.get("message", ""))[:1500]
        rt.note(f"director_{inp.get('kind', 'info')}", "Director: " + msg)
        rt.event("director_note", msg[:500], agent=AGENT, kind=inp.get("kind", "info"))
        return {"ok": True}
    return {"error": f"herramienta desconocida: {name}"}


# ---------------------------------------------------------------- turn (job handler)
def _session(ctx, rt: Runtime, api, st: dict) -> dict:
    row = ctx.db.one("SELECT * FROM director_sessions WHERE production_id=?", (rt.pid,))
    if row and row["agent_id"] == st["agent_id"]:
        return row
    env = ensure_environment(ctx, rt.owner, api)
    remaining = max(0.0, rt.budget - rt.spent())
    cap = min(st["session_budget_usd"], remaining)
    if cap < 0.05:
        raise RuntimeError("presupuesto restante insuficiente para el director")
    s = api.create_session(agent_id=st["agent_id"], environment_id=env, extra_tools=TOOLS, budget_cents=int(cap * 100),
                           title=f"DerteVideos · {rt.prod['command'][:80]}", metadata={"app": "dertevideos", "production_id": rt.pid})
    now = now_iso()
    ctx.db.execute("INSERT OR REPLACE INTO director_sessions (production_id, owner_id, agent_id, agent_version, environment_id, session_id, "
                   "status, turns, list_cost_usd, last_error, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                   (rt.pid, rt.owner, st["agent_id"], (s.get("agent") or {}).get("version"), env, s["id"], s.get("status", "idle"),
                    0, 0.0, None, now, now))
    rt.event("director_session", "Director de producción conectado (Anthropic Managed Agent)", agent=AGENT)
    return ctx.db.one("SELECT * FROM director_sessions WHERE production_id=?", (rt.pid,))


def turn(ctx, job: dict, hb) -> dict:
    pid = job["payload"]["production_id"]
    rt = Runtime(ctx, pid)
    st = get_settings(ctx, rt.owner)
    key = Credentials(ctx.db, ctx.secrets, rt.owner).get("anthropic")
    if not (st["enabled"] and st["agent_id"] and key):
        return {"skipped": "director no configurado"}
    api = ma.client(key)
    try:
        row = _session(ctx, rt, api, st)
    except (ma.AgentAPIError, RuntimeError) as e:
        rt.note("director", f"Director no disponible: {e}")
        return {"skipped": str(e)}
    sid = row["session_id"]
    first = row["turns"] == 0
    hb(0.05, "director: enviando contexto")
    api.message(sid, (CONTEXT + "\n\n" if first else "") + f"[{job['payload'].get('milestone')}] {job['payload'].get('text', '')}")
    t0 = time.time()
    ended, last_stop = False, None
    while time.time() - t0 < TURN_TIMEOUT_S:
        for e in api.events(sid):
            if ctx.db.one("SELECT 1 FROM director_events WHERE event_id=?", (e["id"],)):
                continue
            summary = ""
            if e["type"] == "agent.custom_tool_use":
                hb(None, f"director: {e.get('name')}")
                try:
                    res, err = run_tool(ctx, pid, e.get("name", ""), e.get("input") or {}, hb), False
                except Exception as ex:  # noqa: BLE001 — returned to the agent as a tool error, never hidden
                    res, err = {"error": f"{type(ex).__name__}: {str(ex)[:300]}"}, True
                api.tool_result(sid, e["id"], json.dumps(res, ensure_ascii=False, default=str)[:60000], is_error=err)
                summary = f"{e.get('name')}({json.dumps(e.get('input'), ensure_ascii=False)[:160]})"
                rt.event("director_tool", f"Director → {e.get('name')}", agent=AGENT)
            elif e["type"] == "agent.message":
                summary = " ".join(b.get("text", "") for b in e.get("content", []) if b.get("type") == "text")[:4000]
                if summary.strip():
                    rt.event("director_message", summary[:480], agent=AGENT)
            elif e["type"] == "session.error":
                summary = json.dumps(e.get("error"), ensure_ascii=False)[:500]
                rt.note("director", f"Director: error de sesión {summary}")
            elif e["type"] == "session.status_idle":
                last_stop = (e.get("stop_reason") or {}).get("type")
                if last_stop in ("end_turn", "budget_reached", "retries_exhausted"):
                    ended = True
            elif e["type"] == "session.status_terminated":
                ended, last_stop = True, "terminated"
            ctx.db.execute("INSERT OR IGNORE INTO director_events(event_id, production_id, type, handled, summary, created_at) VALUES (?,?,?,?,?,?)",
                           (e["id"], pid, e["type"], 1, summary, e.get("processed_at") or now_iso()))
        if ended:
            break
        hb(None, "director: trabajando")
        time.sleep(2.5)
    s = api.get_session(sid)
    total = ma.list_cost_usd(s)
    delta = max(0.0, total - float(row["list_cost_usd"] or 0))
    if delta > 0:
        rt.charge(AGENT, "anthropic_agents", "llm", delta, tokens_in=(s.get("usage") or {}).get("input_tokens"),
                  tokens_out=(s.get("usage") or {}).get("output_tokens"), session=sid)
    ctx.db.execute("UPDATE director_sessions SET status=?, turns=turns+1, list_cost_usd=?, last_error=?, updated_at=? WHERE production_id=?",
                   (s.get("status", "idle"), total, None if ended else "turno sin terminar en el tiempo máximo", now_iso(), pid))
    if last_stop == "budget_reached":
        rt.note("director", "El director alcanzó el presupuesto de su sesión; amplíalo en Ajustes → Director para continuar.")
    return {"stop": last_stop, "cost_usd": round(delta, 4)}


def transcript(ctx, pid: str) -> dict:
    row = ctx.db.one("SELECT * FROM director_sessions WHERE production_id=?", (pid,))
    ev = ctx.db.all("SELECT type, summary, created_at FROM director_events WHERE production_id=? AND type IN "
                    "('agent.message','agent.custom_tool_use','session.error') ORDER BY created_at", (pid,))
    pending = ctx.db.one("SELECT status, stage FROM jobs WHERE type='director_turn' AND status IN ('queued','running') "
                         "AND json_extract(payload_json,'$.production_id')=? ORDER BY created_at DESC LIMIT 1", (pid,))
    return {"session": {k: row[k] for k in ("session_id", "agent_id", "status", "turns", "list_cost_usd", "last_error", "updated_at")} if row else None,
            "messages": ev, "working": dict(pending) if pending else None}
