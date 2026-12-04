"""HTTP API (Starlette) + static studio UI.

Auth: HttpOnly SameSite=Strict session cookie (browser) or Bearer token (API
clients). Mutating requests from the browser must send X-DV-CSRF: 1 (a custom
header cross-site forms cannot set). Every project-scoped route checks
ownership.
"""
from __future__ import annotations

import time
from collections import defaultdict, deque
from pathlib import Path

from pydantic import ValidationError
from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from .. import services as svc
from ..db import dumps, loads, new_id, now_iso
from ..planner import costs
from ..planner.blueprint import build_blueprint
from ..planner.claude import PlannerError, plan_with_claude
from ..planner.interpret import parse_edit, parse_request
from ..providers.tts import available_tts
from ..security import decode_token, hash_password, issue_token, verify_password
from ..storage import safe_filename
from ..timeline import Clip, EditError, Timeline, add_clip, fit_to_duration, move_clip, remove_clip, split_clip, \
    trim_clip, trim_timeline_start

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
COOKIE = "dv_session"


# ---------------------------------------------------------------- helpers

class RateLimiter:
    def __init__(self, limit: int, window: float):
        self.limit, self.window = limit, window
        self.hits: dict[str, deque] = defaultdict(deque)

    def check(self, key: str) -> None:
        now = time.monotonic()
        q = self.hits[key]
        while q and now - q[0] > self.window:
            q.popleft()
        if len(q) >= self.limit:
            raise HTTPException(429, "Demasiados intentos; espera un momento")
        q.append(now)


def err(status: int, msg: str, **extra) -> JSONResponse:
    return JSONResponse({"error": msg, **extra}, status_code=status)


async def body_json(request: Request) -> dict:
    try:
        data = await request.json()
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, "JSON inválido") from e
    if not isinstance(data, dict):
        raise HTTPException(400, "se esperaba un objeto JSON")
    return data


def ctx_of(request: Request) -> svc.Context:
    return request.app.state.ctx


def current_user(request: Request) -> dict:
    ctx = ctx_of(request)
    token = request.cookies.get(COOKIE)
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        token = auth[7:]
    uid = decode_token(ctx.settings.secret_key, token) if token else None
    user = ctx.db.one("SELECT id, email, display_name, role FROM users WHERE id=? AND deleted_at IS NULL", (uid,)) if uid else None
    if not user:
        raise HTTPException(401, "No autenticado")
    return user


def owned_project(request: Request, user: dict, pid: str | None = None) -> dict:
    pid = pid or request.path_params["pid"]
    p = ctx_of(request).db.one("SELECT * FROM projects WHERE id=? AND owner_id=?", (pid, user["id"]))
    if not p:
        raise HTTPException(404, "Proyecto no encontrado")
    p["settings"] = loads(p.pop("settings_json"))
    return p


def owned_asset(request: Request, user: dict) -> dict:
    a = ctx_of(request).db.one(
        "SELECT a.* FROM assets a JOIN projects p ON p.id=a.project_id WHERE a.id=? AND p.owner_id=?",
        (request.path_params["aid"], user["id"]))
    if not a:
        raise HTTPException(404, "Asset no encontrado")
    return a


def asset_public(a: dict) -> dict:
    out = {k: a[k] for k in ("id", "project_id", "kind", "origin", "filename", "mime", "size_bytes", "duration_s",
                             "width", "height", "fps", "quality_class", "created_at")}
    out["has_audio"] = bool(a["has_audio"])
    out["has_proxy"] = bool(a["proxy_key"])
    out["has_thumb"] = bool(a["thumb_key"])
    out["analysis"] = loads(a["analysis_json"])
    return out


def job_public(j: dict) -> dict:
    out = {k: j[k] for k in ("id", "project_id", "type", "status", "priority", "progress", "stage", "attempts",
                             "max_attempts", "error", "created_at", "started_at", "finished_at")}
    out["result"] = loads(j.get("result_json")) if "result_json" in j else j.get("result", {})
    out["payload"] = loads(j.get("payload_json")) if "payload_json" in j else j.get("payload", {})
    return out


# ---------------------------------------------------------------- middleware

class SecurityMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if request.method in ("POST", "PUT", "PATCH", "DELETE") and request.url.path.startswith("/api/") \
                and request.cookies.get(COOKIE) and not request.headers.get("authorization") \
                and request.headers.get("x-dv-csrf") != "1":
            return err(403, "Falta la cabecera anti-CSRF")
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' blob: data:; media-src 'self' blob:; style-src 'self' 'unsafe-inline'; "
            "script-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        return response


async def http_error(request: Request, exc: HTTPException):
    return err(exc.status_code, exc.detail)


# ---------------------------------------------------------------- auth

auth_limiter = RateLimiter(10, 60)


async def register(request: Request):
    ctx = ctx_of(request)
    auth_limiter.check(request.client.host if request.client else "?")
    if not ctx.settings.allow_registration:
        return err(403, "Registro desactivado")
    d = await body_json(request)
    email = str(d.get("email", "")).strip().lower()
    if "@" not in email or len(email) > 254:
        return err(400, "Email inválido")
    if ctx.db.one("SELECT 1 FROM users WHERE email=?", (email,)):
        return err(409, "Ese email ya está registrado")
    try:
        ph = hash_password(str(d.get("password", "")))
    except ValueError as e:
        return err(400, str(e))
    uid = new_id("usr_")
    ctx.db.insert("users", {"id": uid, "email": email, "password_hash": ph,
                            "display_name": str(d.get("display_name", ""))[:80], "role": "user",
                            "created_at": now_iso(), "deleted_at": None})
    ctx.db.audit(uid, "user.register", uid, request.client.host if request.client else None)
    return _session_response(ctx, uid, {"id": uid, "email": email}, 201)


async def login(request: Request):
    ctx = ctx_of(request)
    auth_limiter.check(request.client.host if request.client else "?")
    d = await body_json(request)
    email = str(d.get("email", "")).strip().lower()
    u = ctx.db.one("SELECT * FROM users WHERE email=? AND deleted_at IS NULL", (email,))
    if not u or not verify_password(str(d.get("password", "")), u["password_hash"]):
        ctx.db.audit(u["id"] if u else None, "user.login_failed", email, request.client.host if request.client else None)
        return err(401, "Credenciales incorrectas")
    ctx.db.audit(u["id"], "user.login", u["id"], request.client.host if request.client else None)
    return _session_response(ctx, u["id"], {"id": u["id"], "email": u["email"]})


def _session_response(ctx: svc.Context, uid: str, body: dict, status: int = 200) -> JSONResponse:
    token = issue_token(ctx.settings.secret_key, uid, ctx.settings.jwt_ttl_seconds)
    r = JSONResponse({**body, "token": token}, status_code=status)
    r.set_cookie(COOKIE, token, max_age=ctx.settings.jwt_ttl_seconds, httponly=True, samesite="strict",
                 secure=ctx.settings.env in ("production", "staging"), path="/")
    return r


async def logout(request: Request):
    r = JSONResponse({"ok": True})
    r.delete_cookie(COOKIE, path="/")
    return r


async def me(request: Request):
    return JSONResponse(current_user(request))


async def delete_account(request: Request):
    ctx = ctx_of(request)
    u = current_user(request)
    for p in ctx.db.all("SELECT id FROM projects WHERE owner_id=?", (u["id"],)):
        ctx.storage.delete_prefix(f"projects/{p['id']}")
    ctx.db.execute("DELETE FROM projects WHERE owner_id=?", (u["id"],))
    ctx.db.execute("DELETE FROM provider_credentials WHERE user_id=?", (u["id"],))
    ctx.db.execute("UPDATE users SET deleted_at=?, email=?, password_hash='!' WHERE id=?",
                   (now_iso(), f"deleted-{u['id']}@invalid", u["id"]))
    ctx.db.audit(u["id"], "user.delete", u["id"])
    r = JSONResponse({"ok": True})
    r.delete_cookie(COOKIE, path="/")
    return r


# ---------------------------------------------------------------- system

def _creds(request: Request):
    """Unified credential resolution (Ajustes → encrypted store, then environment) for the current user."""
    from ..credentials import Credentials
    return Credentials(ctx_of(request).db, ctx_of(request).secrets, current_user(request)["id"])


async def diagnostics(request: Request):
    from .. import diagnostics as diag
    ctx = ctx_of(request)
    current_user(request)
    return JSONResponse(diag.overview(ctx))

async def capabilities(request: Request):
    ctx = ctx_of(request)
    current_user(request)
    import shutil as _sh
    return JSONResponse({
        "planner": {"rules": True, "claude": bool(_creds(request).get("anthropic")), "claude_model": ctx.settings.claude_model},
        "tts": sorted(available_tts(_creds(request))),
        "render": {"ffmpeg": bool(_sh.which(ctx.settings.ffmpeg_bin)), "encoders": ["libx264"], "max_resolution": "4k"},
        "storage": "local", "queue": "database",
        "phases": {"1": "en curso", "2": "planificada", "3": "planificada", "4": "planificada", "5": "planificada",
                   "6": "planificada"},
    })


# ---------------------------------------------------------------- projects

async def list_projects(request: Request):
    u = current_user(request)
    rows = ctx_of(request).db.all(
        "SELECT p.*, (SELECT COUNT(*) FROM assets a WHERE a.project_id=p.id AND a.origin='upload') AS asset_count, "
        "(SELECT COUNT(*) FROM renders r WHERE r.project_id=p.id) AS render_count "
        "FROM projects p WHERE owner_id=? ORDER BY updated_at DESC", (u["id"],))
    for r in rows:
        r.pop("settings_json", None)
    return JSONResponse(rows)


async def create_project_route(request: Request):
    ctx = ctx_of(request)
    u = current_user(request)
    d = await body_json(request)
    mode = d.get("mode", "supervised")
    qm = d.get("quality_mode", "balanced")
    if mode not in ("supervised", "autonomous") or qm not in ("economy", "balanced", "professional", "maximum"):
        return err(400, "modo inválido")
    try:
        budget = float(d.get("budget_usd", 5.0))
    except (TypeError, ValueError):
        return err(400, "presupuesto inválido")
    if not 0 <= budget <= 10000:
        return err(400, "presupuesto fuera de rango")
    p = svc.create_project(ctx, u["id"], str(d.get("name", "")), budget_usd=budget, mode=mode, quality_mode=qm)
    ctx.db.audit(u["id"], "project.create", p["id"])
    p.pop("settings_json", None)
    return JSONResponse(p, status_code=201)


async def project_detail(request: Request):
    u = current_user(request)
    p = owned_project(request, u)
    ctx = ctx_of(request)
    v, _ = svc.latest_timeline(ctx, p["id"])
    p["timeline_version"] = v
    p["spent_usd"] = round(svc.spent_usd(ctx, p["id"]), 4)
    return JSONResponse(p)


async def update_project(request: Request):
    ctx = ctx_of(request)
    u = current_user(request)
    p = owned_project(request, u)
    d = await body_json(request)
    vals = {}
    if "name" in d:
        vals["name"] = str(d["name"]).strip()[:200] or p["name"]
    if d.get("mode") in ("supervised", "autonomous"):
        vals["mode"] = d["mode"]
    if d.get("quality_mode") in ("economy", "balanced", "professional", "maximum"):
        vals["quality_mode"] = d["quality_mode"]
    if "budget_usd" in d:
        b = float(d["budget_usd"])
        if not 0 <= b <= 10000:
            return err(400, "presupuesto fuera de rango")
        vals["budget_usd"] = b
    if vals:
        svc.touch_project(ctx, p["id"], **vals)
    return JSONResponse(owned_project(request, u))


async def delete_project(request: Request):
    ctx = ctx_of(request)
    u = current_user(request)
    p = owned_project(request, u)
    ctx.db.execute("UPDATE jobs SET status='cancelled' WHERE project_id=? AND status IN ('queued','running')", (p["id"],))
    ctx.storage.delete_prefix(f"projects/{p['id']}")
    ctx.db.execute("DELETE FROM projects WHERE id=?", (p["id"],))
    ctx.db.audit(u["id"], "project.delete", p["id"])
    return JSONResponse({"ok": True})


# ---------------------------------------------------------------- assets

async def upload_asset(request: Request):
    """Raw-body streaming upload: PUT /api/projects/{pid}/assets?filename=clip.mp4
    Streams to storage chunk by chunk, enforcing the size limit, then queues ingest."""
    ctx = ctx_of(request)
    u = current_user(request)
    p = owned_project(request, u)
    filename = safe_filename(request.query_params.get("filename", "upload.bin"))
    declared = int(request.headers.get("content-length") or 0)
    if declared > ctx.settings.max_upload_bytes:
        return err(413, "Archivo demasiado grande")
    aid = new_id("ast_")
    key = svc.asset_key(p["id"], aid, filename)
    path = ctx.storage.local_path(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    import hashlib
    h, total = hashlib.sha256(), 0
    tmp = path.with_suffix(path.suffix + ".part")
    try:
        with open(tmp, "wb") as f:
            async for chunk in request.stream():
                total += len(chunk)
                if total > ctx.settings.max_upload_bytes:
                    raise HTTPException(413, "Archivo demasiado grande")
                h.update(chunk)
                f.write(chunk)
        if total == 0:
            raise HTTPException(400, "Archivo vacío")
        tmp.replace(path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    import mimetypes
    license_type = str(request.query_params.get("license", "user_owned"))[:80]
    ctx.db.insert("assets", {
        "id": aid, "project_id": p["id"], "kind": "other", "origin": "upload", "filename": filename, "storage_key": key,
        "mime": mimetypes.guess_type(filename)[0] or "", "size_bytes": total, "sha256": h.hexdigest(),
        "duration_s": None, "width": None, "height": None, "fps": None, "has_audio": 0, "quality_class": None,
        "probe_json": "{}", "analysis_json": "{}", "proxy_key": None, "thumb_key": None, "created_at": now_iso()})
    ctx.db.insert("asset_licenses", {
        "id": new_id(), "asset_id": aid, "project_id": p["id"], "provider": "user_upload", "provider_asset_id": None,
        "source_url": None, "license_type": license_type, "license_status": "declared",
        "attribution": None, "notes": "Declarado por el usuario al subir el archivo", "created_at": now_iso()})
    jid = ctx.queue.enqueue("ingest_asset", {"asset_id": aid}, project_id=p["id"], owner_id=u["id"], priority=10)
    ctx.db.audit(u["id"], "asset.upload", aid, size=total)
    svc.touch_project(ctx, p["id"])
    return JSONResponse({"asset_id": aid, "job_id": jid, "size_bytes": total, "sha256": h.hexdigest()}, status_code=201)


async def list_assets(request: Request):
    u = current_user(request)
    p = owned_project(request, u)
    rows = ctx_of(request).db.all("SELECT * FROM assets WHERE project_id=? ORDER BY created_at", (p["id"],))
    return JSONResponse([asset_public(a) for a in rows])


async def asset_file(request: Request):
    u = current_user(request)
    a = owned_asset(request, u)
    ctx = ctx_of(request)
    variant = request.path_params.get("variant", "file")
    key = {"file": a["storage_key"], "proxy": a["proxy_key"], "thumb": a["thumb_key"]}.get(variant)
    if not key or not ctx.storage.exists(key):
        raise HTTPException(404, "No disponible")
    disp = "attachment" if request.query_params.get("download") else "inline"
    return FileResponse(ctx.storage.local_path(key), filename=a["filename"] if variant == "file" else None,
                        content_disposition_type=disp)


async def delete_asset(request: Request):
    ctx = ctx_of(request)
    u = current_user(request)
    a = owned_asset(request, u)
    _, tl = svc.latest_timeline(ctx, a["project_id"])
    if a["id"] in tl.asset_ids():
        return err(409, "El asset se usa en el timeline actual; quítalo primero")
    ctx.storage.delete_prefix(f"projects/{a['project_id']}/assets/{a['id']}")
    ctx.db.execute("DELETE FROM assets WHERE id=?", (a["id"],))
    ctx.db.audit(u["id"], "asset.delete", a["id"])
    return JSONResponse({"ok": True})


async def list_licenses(request: Request):
    u = current_user(request)
    p = owned_project(request, u)
    return JSONResponse(ctx_of(request).db.all(
        "SELECT l.*, a.filename FROM asset_licenses l LEFT JOIN assets a ON a.id=l.asset_id WHERE l.project_id=? "
        "ORDER BY l.created_at", (p["id"],)))


# ---------------------------------------------------------------- timeline

async def get_timeline(request: Request):
    ctx = ctx_of(request)
    u = current_user(request)
    p = owned_project(request, u)
    want = request.query_params.get("version")
    if want:
        tl = svc.get_timeline(ctx, p["id"], int(want))
        if tl is None:
            raise HTTPException(404, "Versión no encontrada")
        v = int(want)
    else:
        v, tl = svc.latest_timeline(ctx, p["id"])
    history = ctx.db.all("SELECT version, author, note, created_at FROM timelines WHERE project_id=? ORDER BY version DESC LIMIT 50",
                         (p["id"],))
    return JSONResponse({"version": v, "timeline": tl.model_dump(), "duration": tl.duration,
                         "layout": [{"clip_id": c.id, "start": round(s, 3)} for s, c in tl.main_layout()],
                         "history": history})


async def put_timeline(request: Request):
    ctx = ctx_of(request)
    u = current_user(request)
    p = owned_project(request, u)
    d = await body_json(request)
    base = d.get("base_version")
    cur, _ = svc.latest_timeline(ctx, p["id"])
    if base is not None and int(base) != cur:
        return err(409, "El timeline cambió mientras editabas", current_version=cur)
    try:
        tl = Timeline.model_validate(d.get("timeline", {}))
    except ValidationError as e:
        return err(422, "Timeline inválido", details=e.errors(include_url=False, include_context=False))
    errors = svc.validate_timeline_assets(ctx, p["id"], tl)
    if errors:
        return err(422, "Timeline inválido", details=errors)
    v = svc.save_timeline(ctx, p["id"], tl, author="user", note=str(d.get("note", "edición manual"))[:200])
    return JSONResponse({"version": v})


async def timeline_op(request: Request):
    ctx = ctx_of(request)
    u = current_user(request)
    p = owned_project(request, u)
    d = await body_json(request)
    v, tl = svc.latest_timeline(ctx, p["id"])
    if d.get("base_version") is not None and int(d["base_version"]) != v:
        return err(409, "El timeline cambió", current_version=v)
    op, track = d.get("op"), d.get("track", "V1")
    try:
        if op == "add":
            a = ctx.db.one("SELECT * FROM assets WHERE id=? AND project_id=?", (d.get("asset_id"), p["id"]))
            if not a:
                return err(404, "Asset no encontrado")
            dur = a["duration_s"] or float(d.get("duration", 4.0))
            clip = Clip(asset_id=a["id"], in_s=float(d.get("in_s", 0)), out_s=float(d.get("out_s", dur)),
                        start=float(d.get("start", 0)), label=a["filename"])
            if track != "V1" and not any(t.id == track for t in tl.tracks):
                from ..timeline import Track
                role = d.get("role", "music" if "music" in a["filename"].lower() else "voiceover")
                tl.tracks.append(Track(id=track, kind="audio", role=role))
            tl = add_clip(tl, track, clip, d.get("index"))
        elif op == "remove":
            tl = remove_clip(tl, track, d["clip_id"])
        elif op == "move":
            tl = move_clip(tl, track, d["clip_id"], int(d["index"]))
        elif op == "trim":
            tl = trim_clip(tl, track, d["clip_id"], d.get("in_s"), d.get("out_s"))
        elif op == "split":
            tl = split_clip(tl, track, d["clip_id"], float(d["at"]))
        elif op == "track":
            t = tl.track(track)
            for k in ("muted", "hidden", "locked"):
                if k in d:
                    setattr(t, k, bool(d[k]))
        elif op == "settings":
            s = tl.settings.model_dump()
            s.update({k: d[k] for k in ("aspect", "resolution", "fps") if k in d})
            tl.settings = type(tl.settings).model_validate(s)
        elif op == "cues":
            from ..timeline import Cue
            tl.cues = [Cue.model_validate(c) for c in d.get("cues", [])]
        elif op == "cues_from_script":
            from ..media.subtitles import cues_from_script
            script = str(d.get("script", "")).strip()
            if not script or not tl.main.clips:
                return err(422, "Hace falta guion y al menos un clip en V1")
            tl.cues = cues_from_script(script[:8000], 0.0, tl.duration)
        elif op == "subtitle_style":
            st = tl.subtitle_style.model_dump()
            st.update({k: v2 for k, v2 in d.get("style", {}).items() if k in st})
            tl.subtitle_style = type(tl.subtitle_style).model_validate(st)
        else:
            return err(400, f"operación desconocida: {op}")
    except (EditError, KeyError, ValueError, ValidationError) as e:
        return err(422, str(e))
    errors = svc.validate_timeline_assets(ctx, p["id"], tl)
    if errors:
        return err(422, "; ".join(errors))
    nv = svc.save_timeline(ctx, p["id"], tl, author="user", note=f"op:{op}")
    return JSONResponse({"version": nv})


# ---------------------------------------------------------------- AI command

def apply_edit_intent(tl: Timeline, intent) -> tuple[Timeline, str]:
    op, prm = intent.op, intent.params
    if op == "trim_start":
        return trim_timeline_start(tl, float(prm["seconds"])), f"Eliminados los primeros {prm['seconds']:g} s"
    if op == "shorten_by":
        target = tl.duration - float(prm["seconds"])
        return fit_to_duration(tl, target), f"Acortado {prm['seconds']:g} s (ahora {target:.1f} s)"
    if op == "fit_duration":
        return fit_to_duration(tl, float(prm["seconds"])), f"Ajustado a {prm['seconds']:g} s"
    clips = tl.main.clips
    if op == "move_clip":
        n = len(clips)
        src = n - 1 if prm["from"] == -1 else prm["from"] - 1
        if not 0 <= src < n:
            raise EditError(f"no existe la escena {prm['from']}")
        dst = n - 1 if prm["to"] == -1 else 0
        return move_clip(tl, "V1", clips[src].id, dst), f"Escena {src + 1} movida a la posición {dst + 1}"
    if op == "remove_clip":
        n = len(clips)
        i = n - 1 if prm["index"] == -1 else prm["index"] - 1
        if not 0 <= i < n:
            raise EditError(f"no existe la escena {prm['index']}")
        return remove_clip(tl, "V1", clips[i].id), f"Escena {i + 1} eliminada"
    tl = Timeline.model_validate(tl.model_dump())
    if op == "subtitles":
        tl.subtitle_style.enabled = prm["enabled"]
        return tl, "Subtítulos " + ("activados" if prm["enabled"] else "desactivados")
    if op == "subtitle_position":
        tl.subtitle_style.position = prm["position"]
        return tl, f"Subtítulos movidos: {prm['position']}"
    if op == "mute_main":
        tl.main.muted = True
        return tl, "Audio original silenciado"
    raise EditError(f"intención no soportada: {op}")


async def command(request: Request):
    ctx = ctx_of(request)
    u = current_user(request)
    p = owned_project(request, u)
    d = await body_json(request)
    text = str(d.get("command", "")).strip()
    if not text:
        return err(400, "Escribe una instrucción")
    if len(text) > 8000:
        return err(400, "Instrucción demasiado larga")
    ctx.db.audit(u["id"], "command", p["id"], text=text[:500])

    intent = parse_edit(text)
    if intent:
        v, tl = svc.latest_timeline(ctx, p["id"])
        if not tl.main.clips:
            return err(422, "El timeline está vacío: primero monta el vídeo")
        try:
            new_tl, summary = apply_edit_intent(tl, intent)
        except EditError as e:
            return err(422, str(e), intent=intent.to_dict())
        nv = svc.save_timeline(ctx, p["id"], new_tl, author="ai", note=f"comando: {text[:120]}")
        return JSONResponse({"type": "edit", "intent": intent.to_dict(), "summary": summary, "timeline_version": nv,
                             "planner": "rules"})

    req = parse_request(text).to_dict()
    assets = ctx.db.all("SELECT * FROM assets WHERE project_id=? AND origin IN ('upload','tts') ORDER BY created_at", (p["id"],))
    llm_plan, planner, llm_error, usage = None, "rules", None, None
    claude_key = _creds(request).get("anthropic")
    if claude_key:
        est = costs.estimate_llm(4000, 3500)
        try:
            costs.guard(est, p["budget_usd"], svc.spent_usd(ctx, p["id"]))
            llm_plan, usage = plan_with_claude(claude_key, ctx.settings.claude_model, req, assets)
            planner = "claude"
            svc.record_cost(ctx, p["id"], None, "llm", "actual",
                            costs.estimate_llm(usage["input_tokens"], usage["output_tokens"]), **usage)
        except (PlannerError, costs.BudgetExceeded, OSError) as e:
            llm_error = str(e)
        except Exception as e:  # noqa: BLE001 - network errors from requests
            llm_error = f"{type(e).__name__}: {e}"
    bp = build_blueprint(req, assets, llm_plan)
    if llm_error:
        bp["llm_error"] = llm_error
    bid = new_id("bp_")
    ctx.db.insert("blueprints", {"id": bid, "project_id": p["id"], "command": text, "planner": planner,
                                 "status": "proposed", "data_json": dumps(bp),
                                 "cost_json": dumps(bp["sections"]["estimated_cost"]["value"]), "created_at": now_iso(),
                                 "decided_at": None})
    execute_now = bool(d.get("execute")) or p["mode"] == "autonomous"
    job_id = None
    if execute_now and bp["executable"]:
        job_id = _approve(ctx, u, p, bid)
    return JSONResponse({"type": "blueprint", "blueprint_id": bid, "planner": planner, "blueprint": bp,
                         "job_id": job_id}, status_code=201)


def _approve(ctx: svc.Context, u: dict, p: dict, bid: str) -> str:
    bp_row = ctx.db.one("SELECT * FROM blueprints WHERE id=? AND project_id=?", (bid, p["id"]))
    bp = loads(bp_row["data_json"])
    total = bp["sections"]["estimated_cost"]["value"]["total"]
    costs.guard(total, p["budget_usd"], svc.spent_usd(ctx, p["id"]))
    ctx.db.update("blueprints", bid, {"status": "approved", "decided_at": now_iso()})
    return ctx.queue.enqueue("execute_blueprint", {"blueprint_id": bid}, project_id=p["id"], owner_id=u["id"], priority=5)


async def list_blueprints(request: Request):
    u = current_user(request)
    p = owned_project(request, u)
    rows = ctx_of(request).db.all("SELECT * FROM blueprints WHERE project_id=? ORDER BY created_at DESC LIMIT 20", (p["id"],))
    for r in rows:
        r["blueprint"] = loads(r.pop("data_json"))
        r["cost"] = loads(r.pop("cost_json"))
    return JSONResponse(rows)


async def decide_blueprint(request: Request):
    ctx = ctx_of(request)
    u = current_user(request)
    p = owned_project(request, u)
    bid, action = request.path_params["bid"], request.path_params["action"]
    bp = ctx.db.one("SELECT * FROM blueprints WHERE id=? AND project_id=?", (bid, p["id"]))
    if not bp:
        raise HTTPException(404, "Blueprint no encontrado")
    if bp["status"] != "proposed":
        return err(409, f"El blueprint ya está {bp['status']}")
    if action == "reject":
        ctx.db.update("blueprints", bid, {"status": "rejected", "decided_at": now_iso()})
        return JSONResponse({"ok": True})
    if not loads(bp["data_json"]).get("executable"):
        return err(422, "Este plan aún no se puede ejecutar: sube material visual")
    try:
        jid = _approve(ctx, u, p, bid)
    except costs.BudgetExceeded as e:
        return err(402, str(e))
    return JSONResponse({"job_id": jid})


# ---------------------------------------------------------------- jobs / render

async def auto_edit_route(request: Request):
    ctx = ctx_of(request)
    u = current_user(request)
    p = owned_project(request, u)
    d = await body_json(request)
    payload = {k: d[k] for k in ("duration_s", "aspect", "resolution", "fps", "script", "asset_ids") if k in d}
    jid = ctx.queue.enqueue("auto_edit", payload, project_id=p["id"], owner_id=u["id"], priority=5)
    return JSONResponse({"job_id": jid}, status_code=202)


async def render_route(request: Request):
    ctx = ctx_of(request)
    u = current_user(request)
    p = owned_project(request, u)
    d = await body_json(request)
    v, tl = svc.latest_timeline(ctx, p["id"])
    version = int(d.get("timeline_version") or v)
    tl = svc.get_timeline(ctx, p["id"], version)
    if tl is None or not tl.main.clips:
        return err(422, "El timeline está vacío")
    resolution = d.get("resolution", tl.settings.resolution)
    if resolution not in ("720p", "1080p", "4k"):
        return err(400, "resolución inválida")
    aspect = d.get("aspect", tl.settings.aspect)
    if aspect not in ("9:16", "16:9", "1:1", "4:5"):
        return err(400, "relación de aspecto inválida")
    est = costs.estimate_render(tl.duration, resolution, int(d.get("fps") or tl.settings.fps))
    detail = est.pop("_detail")
    try:
        costs.guard(sum(est.values()), p["budget_usd"], svc.spent_usd(ctx, p["id"]))
    except costs.BudgetExceeded as e:
        return err(402, str(e))
    payload = {"timeline_version": version, "aspect": aspect, "resolution": resolution}
    if d.get("fps"):
        payload["fps"] = int(d["fps"])
    if d.get("platform"):
        payload["platform"] = str(d["platform"])[:40]
    jid = ctx.queue.enqueue("render", payload, project_id=p["id"], owner_id=u["id"], priority=int(d.get("priority", 0)))
    return JSONResponse({"job_id": jid, "estimate": {**est, "detail": detail}}, status_code=202)


async def list_jobs(request: Request):
    ctx = ctx_of(request)
    u = current_user(request)
    pid = request.query_params.get("project_id")
    if pid:
        owned_project(request, u, pid)
        rows = ctx.db.all("SELECT * FROM jobs WHERE project_id=? ORDER BY created_at DESC LIMIT 100", (pid,))
    else:
        rows = ctx.db.all("SELECT * FROM jobs WHERE owner_id=? ORDER BY created_at DESC LIMIT 100", (u["id"],))
    return JSONResponse([job_public(j) for j in rows])


async def job_detail(request: Request):
    ctx = ctx_of(request)
    u = current_user(request)
    j = ctx.db.one("SELECT * FROM jobs WHERE id=? AND owner_id=?", (request.path_params["jid"], u["id"]))
    if not j:
        raise HTTPException(404, "Trabajo no encontrado")
    return JSONResponse(job_public(j))


async def job_action(request: Request):
    ctx = ctx_of(request)
    u = current_user(request)
    j = ctx.db.one("SELECT * FROM jobs WHERE id=? AND owner_id=?", (request.path_params["jid"], u["id"]))
    if not j:
        raise HTTPException(404, "Trabajo no encontrado")
    action = request.path_params["action"]
    if action == "cancel":
        return JSONResponse({"ok": ctx.queue.cancel(j["id"])})
    if action == "retry":
        if j["status"] not in ("failed", "cancelled"):
            return err(409, "Solo se reintentan trabajos fallidos o cancelados")
        jid = ctx.queue.enqueue(j["type"], loads(j["payload_json"]), project_id=j["project_id"], owner_id=u["id"],
                                priority=j["priority"])
        return JSONResponse({"job_id": jid})
    raise HTTPException(404, "acción desconocida")


async def list_renders(request: Request):
    ctx = ctx_of(request)
    u = current_user(request)
    p = owned_project(request, u)
    rows = ctx.db.all("SELECT r.*, a.filename, a.size_bytes FROM renders r LEFT JOIN assets a ON a.id=r.output_asset_id "
                      "WHERE r.project_id=? ORDER BY r.created_at DESC", (p["id"],))
    for r in rows:
        r["quality_report"] = loads(r.pop("quality_report_json"))
        r["qc_report"] = loads(r.pop("qc_report_json"))
    return JSONResponse(rows)


async def project_costs(request: Request):
    ctx = ctx_of(request)
    u = current_user(request)
    p = owned_project(request, u)
    rows = ctx.db.all("SELECT category, kind, SUM(amount_usd) AS total, COUNT(*) AS n FROM cost_entries WHERE project_id=? "
                      "GROUP BY category, kind ORDER BY category", (p["id"],))
    return JSONResponse({"budget_usd": p["budget_usd"], "spent_usd": round(svc.spent_usd(ctx, p["id"]), 4), "breakdown": rows,
                         "prices": costs.prices()})


# ---------------------------------------------------------------- notifications

async def notifications(request: Request):
    u = current_user(request)
    return JSONResponse(ctx_of(request).db.all(
        "SELECT * FROM notifications WHERE user_id=? ORDER BY created_at DESC LIMIT 50", (u["id"],)))


async def notifications_read(request: Request):
    u = current_user(request)
    ctx_of(request).db.execute("UPDATE notifications SET read_at=? WHERE user_id=? AND read_at IS NULL", (now_iso(), u["id"]))
    return JSONResponse({"ok": True})


# ---------------------------------------------------------------- app

async def index(request: Request):
    return FileResponse(WEB_DIR / "index.html")


async def service_worker(request: Request):
    r = FileResponse(WEB_DIR / "sw.js", media_type="application/javascript")
    r.headers["Cache-Control"] = "no-cache"
    r.headers["Service-Worker-Allowed"] = "/"
    return r


async def manifest(request: Request):
    r = FileResponse(WEB_DIR / "manifest.webmanifest", media_type="application/manifest+json")
    r.headers["Cache-Control"] = "no-cache"
    return r


async def health(request: Request):
    ctx_of(request).db.one("SELECT 1")
    from .. import version
    return JSONResponse({"ok": True, "version": version.sha()[:12]})


def create_app(ctx: svc.Context | None = None) -> Starlette:
    routes = [
        Route("/", index),
        Route("/healthz", health),
        Route("/sw.js", service_worker),
        Route("/manifest.webmanifest", manifest),
        Route("/api/auth/register", register, methods=["POST"]),
        Route("/api/auth/login", login, methods=["POST"]),
        Route("/api/auth/logout", logout, methods=["POST"]),
        Route("/api/auth/me", me),
        Route("/api/account", delete_account, methods=["DELETE"]),
        Route("/api/system/capabilities", capabilities),
        Route("/api/system/diagnostics", diagnostics),
        Route("/api/projects", list_projects, methods=["GET"]),
        Route("/api/projects", create_project_route, methods=["POST"]),
        Route("/api/projects/{pid}", project_detail, methods=["GET"]),
        Route("/api/projects/{pid}", update_project, methods=["PATCH"]),
        Route("/api/projects/{pid}", delete_project, methods=["DELETE"]),
        Route("/api/projects/{pid}/assets", list_assets, methods=["GET"]),
        Route("/api/projects/{pid}/assets", upload_asset, methods=["PUT"]),
        Route("/api/projects/{pid}/licenses", list_licenses),
        Route("/api/projects/{pid}/timeline", get_timeline, methods=["GET"]),
        Route("/api/projects/{pid}/timeline", put_timeline, methods=["PUT"]),
        Route("/api/projects/{pid}/timeline/ops", timeline_op, methods=["POST"]),
        Route("/api/projects/{pid}/command", command, methods=["POST"]),
        Route("/api/projects/{pid}/blueprints", list_blueprints),
        Route("/api/projects/{pid}/blueprints/{bid}/{action:str}", decide_blueprint, methods=["POST"]),
        Route("/api/projects/{pid}/auto-edit", auto_edit_route, methods=["POST"]),
        Route("/api/projects/{pid}/render", render_route, methods=["POST"]),
        Route("/api/projects/{pid}/renders", list_renders),
        Route("/api/projects/{pid}/costs", project_costs),
        Route("/api/assets/{aid}", delete_asset, methods=["DELETE"]),
        Route("/api/assets/{aid}/{variant:str}", asset_file),
        Route("/api/jobs", list_jobs),
        Route("/api/jobs/{jid}", job_detail),
        Route("/api/jobs/{jid}/{action:str}", job_action, methods=["POST"]),
        Route("/api/notifications", notifications),
        Route("/api/notifications/read", notifications_read, methods=["POST"]),
        Mount("/static", StaticFiles(directory=WEB_DIR), name="static"),
    ]
    from .intelligence import ROUTES as INTEL_ROUTES
    from .productions import ROUTES as PRODUCTION_ROUTES
    routes[2:2] = INTEL_ROUTES + PRODUCTION_ROUTES
    app = Starlette(routes=routes, middleware=[Middleware(SecurityMiddleware)],
                    exception_handlers={HTTPException: http_error})
    app.state.ctx = ctx or svc.build_context()
    return app
