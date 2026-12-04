"""Derte Intelligence API: market decisions, settings, history, calibration, YouTube link/OAuth."""
from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse
from starlette.routing import Route

from ..agents import market, orchestrator
from ..db import loads, new_id, now_iso
from ..intelligence import calibration as calib
from ..providers import market as msrc
from .app import body_json, ctx_of, current_user, err


def _owned(request: Request, user: dict) -> dict:
    p = ctx_of(request).db.one("SELECT * FROM productions WHERE id=? AND owner_id=?", (request.path_params["prid"], user["id"]))
    if not p:
        raise HTTPException(404, "Producción no encontrada")
    return p


async def market_action(request: Request):
    ctx = ctx_of(request)
    u = current_user(request)
    p = _owned(request, u)
    act = request.path_params["action"]
    d = await body_json(request)
    try:
        if act == "approve":
            market.approve(ctx, p["id"], title=d.get("title"), notes=d.get("notes"))
        elif act == "modify":
            market.modify(ctx, p["id"], instruction=str(d.get("instruction", "")), new_idea=d.get("new_idea"))
        elif act == "reject":
            market.reject(ctx, p["id"])
        else:
            raise HTTPException(404, "acción desconocida")
    except ValueError as e:
        return err(409, str(e))
    ctx.db.audit(u["id"], f"market.{act}", p["id"])
    return JSONResponse(orchestrator.overview(ctx, p["id"]))


async def settings(request: Request):
    ctx = ctx_of(request)
    u = current_user(request)
    if request.method == "PUT":
        try:
            market.save_settings(ctx, u["id"], await body_json(request))
        except (ValueError, TypeError) as e:
            return err(400, str(e))
        ctx.db.audit(u["id"], "intel.settings", None)
    return JSONResponse(market.get_settings(ctx, u["id"]))


async def analyses(request: Request):
    ctx = ctx_of(request)
    u = current_user(request)
    rows = ctx.db.all(
        "SELECT a.id, a.production_id, a.round, a.idea, a.status, a.score, a.recommendation, a.confidence, a.decision, a.cost_usd, "
        "a.created_at, p.status AS production_status, json_extract(a.report_json,'$.topic') AS topic, "
        "json_extract(a.report_json,'$.prediction.sufficient') AS sufficient, json_extract(a.report_json,'$.prediction.v365') AS v365, "
        "(SELECT youtube_video_id FROM published_videos v WHERE v.production_id=a.production_id) AS youtube_video_id "
        "FROM market_analyses a LEFT JOIN productions p ON p.id=a.production_id WHERE a.owner_id=? ORDER BY a.created_at DESC LIMIT 200",
        (u["id"],))
    for r in rows:
        r["v365"] = loads(r["v365"]) if r["v365"] else None
    return JSONResponse(rows)


async def analysis_detail(request: Request):
    ctx = ctx_of(request)
    u = current_user(request)
    a = ctx.db.one("SELECT * FROM market_analyses WHERE id=? AND owner_id=?", (request.path_params["aid"], u["id"]))
    if not a:
        raise HTTPException(404, "Análisis no encontrado")
    return JSONResponse({**{k: a[k] for k in ("id", "production_id", "round", "idea", "score", "recommendation", "confidence",
                                                "decision", "cost_usd", "created_at")}, "report": loads(a["report_json"])})


async def calibration(request: Request):
    ctx = ctx_of(request)
    u = current_user(request)
    rep = calib.report(ctx.db, u["id"])
    rep["tracked"] = ctx.db.all(
        "SELECT v.production_id, v.youtube_video_id, v.title, v.published_at, v.next_check_at, v.last_error, "
        "(SELECT views FROM video_outcomes o WHERE o.production_id=v.production_id ORDER BY fetched_at DESC LIMIT 1) AS views, "
        "(SELECT age_days FROM video_outcomes o WHERE o.production_id=v.production_id ORDER BY fetched_at DESC LIMIT 1) AS age_days "
        "FROM published_videos v WHERE v.owner_id=? ORDER BY v.linked_at DESC", (u["id"],))
    return JSONResponse(rep)


async def publication(request: Request):
    ctx = ctx_of(request)
    u = current_user(request)
    p = _owned(request, u)
    if request.method == "DELETE":
        ctx.db.execute("DELETE FROM published_videos WHERE production_id=?", (p["id"],))
        return JSONResponse({"ok": True})
    d = await body_json(request)
    try:
        r = market.link_video(ctx, p["id"], u["id"], str(d.get("url", "")))
    except ValueError as e:
        return err(400, str(e))
    ctx.db.audit(u["id"], "intel.link_video", p["id"], video=r["youtube_video_id"])
    return JSONResponse(market.performance(ctx, p["id"]))


async def performance(request: Request):
    ctx = ctx_of(request)
    u = current_user(request)
    p = _owned(request, u)
    return JSONResponse(market.performance(ctx, p["id"]))


# ---------------------------------------------------------------- YouTube OAuth (read-only scopes)

async def yt_connect(request: Request):
    ctx = ctx_of(request)
    u = current_user(request)
    if not msrc.oauth_config():
        return err(400, "Falta configurar GOOGLE_OAUTH_CLIENT_ID, GOOGLE_OAUTH_CLIENT_SECRET y GOOGLE_OAUTH_REDIRECT_URI en el servidor")
    state = secrets.token_urlsafe(24)
    cutoff = (datetime.now(timezone.utc) - timedelta(minutes=15)).isoformat(timespec="milliseconds")
    ctx.db.execute("DELETE FROM oauth_states WHERE created_at < ?", (cutoff,))
    ctx.db.execute("INSERT INTO oauth_states(state, user_id, created_at) VALUES (?,?,?)", (state, u["id"], now_iso()))
    return RedirectResponse(msrc.auth_url(state, request.query_params.get("monetary") == "1"), status_code=302)


async def yt_callback(request: Request):
    # The session cookie is SameSite=Strict, so it is not sent on Google's cross-site redirect.
    # The single-use, 15-minute, unguessable `state` (created by the logged-in user) identifies the account.
    ctx = ctx_of(request)
    q = request.query_params
    cutoff = (datetime.now(timezone.utc) - timedelta(minutes=15)).isoformat(timespec="milliseconds")
    row = ctx.db.one("SELECT user_id FROM oauth_states WHERE state=? AND created_at >= ?", (q.get("state", ""), cutoff))
    ctx.db.execute("DELETE FROM oauth_states WHERE state=?", (q.get("state", ""),))
    if not row:
        return RedirectResponse("/#/intel?youtube=error_state", status_code=302)
    u = {"id": row["user_id"]}
    if q.get("error") or not q.get("code"):
        return RedirectResponse("/#/intel?youtube=denied", status_code=302)
    try:
        tok = msrc.exchange_code(q["code"])
    except msrc.SourceUnavailable:
        return RedirectResponse("/#/intel?youtube=error", status_code=302)
    if not tok.get("refresh_token"):
        return RedirectResponse("/#/intel?youtube=no_refresh", status_code=302)
    ct = ctx.secrets.encrypt(tok["refresh_token"])
    now = now_iso()
    ctx.db.execute("DELETE FROM provider_credentials WHERE user_id=? AND provider='youtube_oauth'", (u["id"],))
    ctx.db.insert("provider_credentials", {"id": new_id(), "user_id": u["id"], "provider": "youtube_oauth", "scopes": tok.get("scope", ""),
                                           "token_ciphertext": ct, "expires_at": None, "status": "connected", "created_at": now, "updated_at": now})
    ctx.db.audit(u["id"], "intel.youtube_connected", None)
    return RedirectResponse("/#/intel?youtube=ok", status_code=302)


async def yt_disconnect(request: Request):
    ctx = ctx_of(request)
    u = current_user(request)
    ctx.db.execute("DELETE FROM provider_credentials WHERE user_id=? AND provider='youtube_oauth'", (u["id"],))
    ctx.db.audit(u["id"], "intel.youtube_disconnected", None)
    return JSONResponse(market.get_settings(ctx, u["id"]))


ROUTES = [
    Route("/api/productions/{prid}/market/{action:str}", market_action, methods=["POST"]),
    Route("/api/productions/{prid}/publication", publication, methods=["POST", "DELETE"]),
    Route("/api/productions/{prid}/performance", performance),
    Route("/api/intel/settings", settings, methods=["GET", "PUT"]),
    Route("/api/intel/analyses", analyses),
    Route("/api/intel/analyses/{aid}", analysis_detail),
    Route("/api/intel/calibration", calibration),
    Route("/api/youtube/connect", yt_connect),
    Route("/api/youtube/callback", yt_callback),
    Route("/api/youtube", yt_disconnect, methods=["DELETE"]),
]


# ---------------------------------------------------------------- Production Director (Anthropic Managed Agent)

async def director_settings(request: Request):
    from ..agents import director_agent
    ctx = ctx_of(request)
    u = current_user(request)
    if request.method == "PUT":
        try:
            director_agent.save_settings(ctx, u["id"], await body_json(request))
        except (ValueError, TypeError) as e:
            return err(400, str(e))
        ctx.db.audit(u["id"], "director.settings", None)
    return JSONResponse(director_agent.get_settings(ctx, u["id"]))


async def director_verify(request: Request):
    import asyncio
    from ..agents import director_agent
    ctx = ctx_of(request)
    u = current_user(request)
    res = await asyncio.to_thread(director_agent.verify, ctx, u["id"])
    return JSONResponse({"result": res, "settings": director_agent.get_settings(ctx, u["id"])})


async def production_director(request: Request):
    from ..agents import director_agent
    ctx = ctx_of(request)
    u = current_user(request)
    p = _owned(request, u)
    if request.method == "POST":
        d = await body_json(request)
        msg = str(d.get("message", "")).strip()
        if len(msg) < 2:
            return err(400, "Escribe un mensaje para el director")
        jid = director_agent.maybe_turn(ctx, p["id"], "usuario", "Mensaje del usuario: " + msg[:4000])
        if not jid:
            return err(409, "El director no está configurado: añade el ID del agente y la clave de Claude en Ajustes")
    return JSONResponse(director_agent.transcript(ctx, p["id"]))


ROUTES += [
    Route("/api/director/settings", director_settings, methods=["GET", "PUT"]),
    Route("/api/director/verify", director_verify, methods=["POST"]),
    Route("/api/productions/{prid}/director", production_director, methods=["GET", "POST"]),
]
