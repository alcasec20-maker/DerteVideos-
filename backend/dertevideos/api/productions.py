"""Phase 2 API: autonomous productions, library, acquisition queue, providers, budget."""
from __future__ import annotations

import hashlib
import tempfile
from pathlib import Path

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse
from starlette.routing import Route

from .. import library, services as svc
from ..agents import orchestrator
from ..credentials import KEYLESS, PROVIDERS, Credentials
from ..providers.check import CHECKS as _CHECKS

CHECKABLE = set(_CHECKS)
from ..db import dumps, loads, now_iso
from ..planner import costs
from .app import body_json, ctx_of, current_user, err


def _owned_production(request: Request, user: dict) -> dict:
    p = ctx_of(request).db.one("SELECT * FROM productions WHERE id=? AND owner_id=?", (request.path_params["prid"], user["id"]))
    if not p:
        raise HTTPException(404, "Producción no encontrada")
    return p


async def estimate(request: Request):
    ctx = ctx_of(request)
    u = current_user(request)
    q = request.query_params
    cmd = q.get("command", "")
    try:
        dur = float(q["duration_s"]) if q.get("duration_s") else None
    except ValueError:
        return err(400, "duración inválida")
    blockers, avail = orchestrator.preflight(ctx, u["id"], stage="market")
    later, _ = orchestrator.preflight(ctx, u["id"], stage="production")
    warnings = [b for b in later if b not in blockers]
    est = orchestrator.estimate(cmd, {"resolution": q.get("resolution", "4k"), "fps": 24}, avail, duration_s=dur)
    return JSONResponse({"estimate": est, "blockers": blockers, "warnings": warnings, "availability": avail})


async def create(request: Request):
    ctx = ctx_of(request)
    u = current_user(request)
    d = await body_json(request)
    cmd = str(d.get("command", "")).strip()
    if len(cmd) < 10:
        return err(400, "Describe el documental que quieres producir")
    if len(cmd) > 6000:
        return err(400, "Instrucción demasiado larga")
    budget = d.get("budget_usd")
    if budget is not None:
        budget = float(budget)
        if not 0 < budget <= 5000:
            return err(400, "Presupuesto fuera de rango")
    mode = d.get("mode", "autonomous")
    if mode not in ("autonomous", "manual"):
        return err(400, "modo inválido")
    overrides = {k: v for k, v in (d.get("overrides") or {}).items()
                 if k in ("resolution", "aspect", "fps", "burn_subtitles", "quality_crf", "duration_s", "language", "style")}
    if overrides.get("resolution") not in (None, "720p", "1080p", "4k"):
        return err(400, "resolución inválida")
    if overrides.get("aspect") not in (None, "16:9", "9:16", "1:1"):
        return err(400, "formato inválido")
    if overrides.get("language") not in (None, "es-ES", "es-419", "en-US"):
        return err(400, "idioma inválido")
    if "duration_s" in overrides:
        try:
            overrides["duration_s"] = float(overrides["duration_s"])
        except (TypeError, ValueError):
            return err(400, "duración inválida")
        if not 30 <= overrides["duration_s"] <= 3600:
            return err(400, "duración fuera de rango (30 s – 60 min)")
    if "style" in overrides:
        overrides["style"] = str(overrides["style"])[:200]
    pid = d.get("project_id")
    if pid:
        if not ctx.db.one("SELECT 1 FROM projects WHERE id=? AND owner_id=?", (pid, u["id"])):
            return err(404, "Proyecto no encontrado")
    else:
        pid = svc.create_project(ctx, u["id"], cmd[:80], budget_usd=budget or costs.default_production_budget_usd(),
                                 mode="autonomous", quality_mode="maximum")["id"]
    voice = {"elevenlabs": d["voice_id"]} if d.get("voice_id") else {}
    prid = orchestrator.create_production(ctx, u["id"], pid, cmd, budget_usd=budget, mode=mode, overrides=overrides, voice=voice)
    ctx.db.audit(u["id"], "production.create", prid, command=cmd[:300])
    return JSONResponse(orchestrator.overview(ctx, prid), status_code=201)


async def list_productions(request: Request):
    u = current_user(request)
    rows = ctx_of(request).db.all(
        "SELECT p.id, p.command, p.status, p.budget_usd, p.created_at, p.finished_at, p.output_asset_id, p.project_id, "
        "json_extract(p.spec_json,'$.director.title') AS title, json_extract(p.state_json,'$.art.status') AS art_status, json_extract(p.state_json,'$.market.status') AS market_status, json_extract(p.state_json,'$.market.score') AS market_score, json_extract(p.spec_json,'$.settings.resolution') AS resolution, "
        "(SELECT json_extract(t.output_json,'$.files.jpg') FROM production_tasks t WHERE t.production_id=p.id AND t.key='delivery' "
        " AND t.status='done') AS thumb_asset_id, (SELECT a.duration_s FROM assets a WHERE a.id=p.output_asset_id) AS duration_s, "
        "(SELECT COUNT(*) FROM production_tasks t WHERE t.production_id=p.id AND t.key LIKE 'scene:%:render') AS scenes_total, "
        "(SELECT COUNT(*) FROM production_tasks t WHERE t.production_id=p.id AND t.key LIKE 'scene:%:render' AND t.status='done') AS scenes_done, "
        "(SELECT COALESCE(SUM(amount_usd),0) FROM cost_entries c WHERE c.production_id=p.id AND c.kind='actual') AS spent_usd "
        "FROM productions p WHERE owner_id=? ORDER BY created_at DESC LIMIT 100", (u["id"],))
    return JSONResponse(rows)


async def detail(request: Request):
    u = current_user(request)
    p = _owned_production(request, u)
    return JSONResponse(orchestrator.overview(ctx_of(request), p["id"]))


async def action(request: Request):
    ctx = ctx_of(request)
    u = current_user(request)
    p = _owned_production(request, u)
    act = request.path_params["action"]
    if act == "cancel":
        orchestrator.cancel(ctx, p["id"])
    elif act == "resume":
        if p["status"] in ("completed",):
            return err(409, "La producción ya terminó")
        blockers = orchestrator.resume(ctx, p["id"])
        if blockers:
            return err(409, blockers[0]["message"], blockers=blockers)
    elif act == "budget":
        d = await body_json(request)
        b = float(d.get("budget_usd", 0))
        if not 0 < b <= 5000:
            return err(400, "Presupuesto fuera de rango")
        ctx.db.execute("UPDATE productions SET budget_usd=?, updated_at=? WHERE id=?", (b, now_iso(), p["id"]))
        ctx.db.audit(u["id"], "production.budget", p["id"], budget=b)
    else:
        raise HTTPException(404, "acción desconocida")
    return JSONResponse(orchestrator.overview(ctx, p["id"]))


# ---------------------------------------------------------------- library

async def library_list(request: Request):
    ctx = ctx_of(request)
    u = current_user(request)
    q = request.query_params.get("q", "").strip()
    kind = request.query_params.get("kind")
    has_more = False
    if q:
        rows = library.search(ctx, u["id"], q, kinds=[kind] if kind else None, limit=60, min_score=0.05)
    else:
        sql, params = "SELECT * FROM library_assets WHERE owner_id=?", [u["id"]]
        if kind:
            sql += " AND kind=?"; params.append(kind)
        try:
            limit = max(1, min(120, int(request.query_params.get("limit", 48))))
            offset = max(0, int(request.query_params.get("offset", 0)))
        except ValueError:
            return err(400, "paginación inválida")
        rows = ctx.db.all(sql + " ORDER BY created_at DESC LIMIT ? OFFSET ?", (*params, limit + 1, offset))
        has_more = len(rows) > limit
        rows = rows[:limit]
    stats = ctx.db.one("SELECT COUNT(*) n, COALESCE(SUM(acquisition_cost_usd),0) cost, COALESCE(SUM(usage_count),0) uses "
                       "FROM library_assets WHERE owner_id=?", (u["id"],))
    saved = ctx.db.one("SELECT COALESCE(SUM(saved_usd),0) s FROM library_usage lu JOIN library_assets la ON la.id=lu.library_asset_id "
                       "WHERE la.owner_id=?", (u["id"],))
    return JSONResponse({"items": [library.public(r) for r in rows], "stats": {**stats, "saved_usd": saved["s"]},
                         "has_more": has_more})


async def library_thumb(request: Request):
    """Lightweight cached JPEG thumbnail (never streams the original to the gallery)."""
    import asyncio
    ctx = ctx_of(request)
    u = current_user(request)
    r = ctx.db.one("SELECT * FROM library_assets WHERE id=? AND owner_id=?", (request.path_params["lid"], u["id"]))
    if not r:
        raise HTTPException(404, "No encontrado")
    key = f"library/{u['id']}/{r['id']}/thumb.jpg"
    if not ctx.storage.exists(key):
        if r["kind"] not in ("image", "map", "texture", "video", "animation", "character", "set"):
            raise HTTPException(404, "Sin miniatura")
        src, dst = ctx.storage.local_path(r["storage_key"]), ctx.storage.local_path(key)
        dst.parent.mkdir(parents=True, exist_ok=True)

        def make():
            if r["kind"] in ("video", "animation"):
                import subprocess
                at = min(1.0, (r["duration_s"] or 2) / 3)
                subprocess.run([ctx.settings.ffmpeg_bin, "-loglevel", "error", "-y", "-ss", f"{at:.2f}", "-i", str(src), "-frames:v", "1",
                                "-vf", "scale=480:-2", "-q:v", "5", str(dst)], timeout=60, check=True)
            else:
                from PIL import Image
                with Image.open(src) as im:
                    im = im.convert("RGB")
                    im.thumbnail((480, 480))
                    im.save(dst, "JPEG", quality=78, optimize=True)
        try:
            await asyncio.to_thread(make)
        except Exception as e:  # noqa: BLE001
            raise HTTPException(404, "Miniatura no disponible") from e
    resp = FileResponse(ctx.storage.local_path(key), media_type="image/jpeg")
    resp.headers["Cache-Control"] = "private, max-age=86400"
    return resp


async def library_file(request: Request):
    ctx = ctx_of(request)
    u = current_user(request)
    r = ctx.db.one("SELECT * FROM library_assets WHERE id=? AND owner_id=?", (request.path_params["lid"], u["id"]))
    if not r:
        raise HTTPException(404, "No encontrado")
    return FileResponse(ctx.storage.local_path(r["storage_key"]), filename=r["filename"])


async def library_import(request: Request):
    """Streaming import of a legitimately obtained asset (e.g. Envato Elements download).
    PUT /api/library/import?filename=&kind=&provider=&license=&license_code=&tags=&era=&location=&project_id=&queue_id="""
    ctx = ctx_of(request)
    u = current_user(request)
    q = request.query_params
    kind = q.get("kind", "video")
    if kind not in library.LIB_KINDS:
        return err(400, "tipo inválido")
    provider = q.get("provider", "user_upload")[:40]
    lic = q.get("license", "user_owned")[:60]
    scope = []
    if provider == "envato_elements":
        # Elements licences are registered per project: scope the asset to that project.
        if not q.get("project_id") or not q.get("license_code"):
            return err(400, "Para Envato Elements indica el proyecto y el código de licencia registrado en Elements")
        if not ctx.db.one("SELECT 1 FROM projects WHERE id=? AND owner_id=?", (q["project_id"], u["id"])):
            return err(404, "Proyecto no encontrado")
        scope, lic = [q["project_id"]], "envato_elements"
    tmpdir = Path(tempfile.mkdtemp(dir=ctx.settings.work_dir))
    dest = tmpdir / (q.get("filename") or "import.bin").replace("/", "_")[:120]
    total = 0
    with open(dest, "wb") as f:
        async for chunk in request.stream():
            total += len(chunk)
            if total > ctx.settings.max_upload_bytes:
                raise HTTPException(413, "Archivo demasiado grande")
            f.write(chunk)
    if not total:
        return err(400, "Archivo vacío")
    lid, created = library.add_to_library(
        ctx, u["id"], dest, kind=kind, provider=provider, license=lic, project_scope=scope,
        attribution=q.get("attribution"), source_url=q.get("source_url"), tags=q.get("tags", ""),
        description=q.get("description", "") + (f" [licencia: {q['license_code']}]" if q.get("license_code") else ""),
        era=q.get("era"), location=q.get("location"), commercial_ok=q.get("commercial", "1") == "1",
        acquisition_cost_usd=float(q.get("cost_usd", 0) or 0))
    dest.unlink(missing_ok=True)
    if q.get("queue_id"):
        ctx.db.execute("UPDATE acquisition_queue SET status='imported', library_asset_id=? WHERE id=? AND owner_id=?",
                       (lid, q["queue_id"], u["id"]))
    ctx.db.audit(u["id"], "library.import", lid, provider=provider, license=lic)
    return JSONResponse({"id": lid, "created": created}, status_code=201 if created else 200)


async def acquisitions(request: Request):
    u = current_user(request)
    return JSONResponse(ctx_of(request).db.all(
        "SELECT * FROM acquisition_queue WHERE owner_id=? ORDER BY status='pending' DESC, created_at DESC LIMIT 200", (u["id"],)))


async def acquisition_dismiss(request: Request):
    u = current_user(request)
    ctx_of(request).db.execute("UPDATE acquisition_queue SET status='dismissed' WHERE id=? AND owner_id=?",
                               (request.path_params["qid"], u["id"]))
    return JSONResponse({"ok": True})


# ---------------------------------------------------------------- providers & budget

def _last_checks(ctx, uid: str) -> dict:
    return {r["provider"]: {"status": r["status"], **loads(r["detail_json"]), "checked_at": r["checked_at"]}
            for r in ctx.db.all("SELECT * FROM provider_checks WHERE user_id=?", (uid,))}


def _provider_list(ctx, uid: str) -> list[dict]:
    from ..media.blender import engine
    creds = Credentials(ctx.db, ctx.secrets, uid)
    checks = _last_checks(ctx, uid)
    out = []
    for k, v in PROVIDERS.items():
        inf = creds.info(k)
        out.append({"id": k, "label": v[1], "unlocks": v[2], "env": v[0] or None, "keyless": k in KEYLESS,
                    "configured": inf["configured"], "source": inf.get("source"), "hint": inf.get("hint"),
                    "stored_unreadable": inf.get("stored_unreadable", False), "env_var": inf.get("env_var"),
                    "checkable": k in CHECKABLE, "check": checks.get(k)})
    b = engine.binary_info()
    out.append({"id": "blender", "label": "Blender · motor 3D local", "unlocks": "Escenas 3D, reconstrucciones, personajes estilizados, "
                "mapas en relieve y animación por bpy en modo headless. Gratuito, sin clave API.", "env": "DV_BLENDER_BIN", "keyless": True,
                "local": True, "configured": bool(b["path"]), "source": f"{b['version'] or 'Blender'} · {b['device']}" if b["path"] else None,
                "checkable": True, "check": checks.get("blender")})
    return out


async def providers(request: Request):
    ctx = ctx_of(request)
    u = current_user(request)
    return JSONResponse({"providers": _provider_list(ctx, u["id"])})


def _store_check(ctx, uid: str, name: str, res: dict) -> None:
    detail = {k: v for k, v in res.items() if k in ("error", "label", "ms", "http", "models", "credits", "chars_left", "tier",
                                                    "version", "render_seconds", "device", "binary")}
    detail["models"] = (detail.get("models") or [])[:8]
    ctx.db.execute("INSERT INTO provider_checks(user_id, provider, status, detail_json, checked_at) VALUES (?,?,?,?,?) "
                   "ON CONFLICT(user_id, provider) DO UPDATE SET status=excluded.status, detail_json=excluded.detail_json, "
                   "checked_at=excluded.checked_at", (uid, name, res.get("status", "error"), dumps(detail), now_iso()))


async def provider_check(request: Request):
    """Real connectivity/credential check, all providers or one (?provider=). Results are stored and shown."""
    import asyncio
    from ..providers.check import check_one
    ctx = ctx_of(request)
    u = current_user(request)
    creds = Credentials(ctx.db, ctx.secrets, u["id"])
    only = request.path_params.get("provider") or request.query_params.get("provider")
    names = [only] if only else sorted(CHECKABLE)
    if any(n not in CHECKABLE for n in names):
        return err(404, "Proveedor sin comprobación disponible")

    async def one(n):
        return n, await asyncio.to_thread(check_one, n, None if n == "blender" else creds.get(n))
    res = dict(await asyncio.gather(*(one(n) for n in names)))
    for n, r in res.items():
        _store_check(ctx, u["id"], n, r)
    ctx.db.audit(u["id"], "providers.check", only, ok=[k for k, v in res.items() if v.get("ok")])
    return JSONResponse({"results": res, "providers": _provider_list(ctx, u["id"])})


async def regenerate(request: Request):
    ctx = ctx_of(request)
    u = current_user(request)
    p = _owned_production(request, u)
    d = await body_json(request)
    what = d.get("what", "all")
    n = int(request.path_params["scene"])
    if what not in ("narration", "visuals", "all"):
        return err(400, "what debe ser narration, visuals o all")
    if not ctx.db.one("SELECT 1 FROM production_tasks WHERE production_id=? AND key=?", (p["id"], f"scene:{n}:render")):
        return err(404, "Escena no encontrada")
    orchestrator.regenerate_scene(ctx, p["id"], n, what)
    return JSONResponse(orchestrator.overview(ctx, p["id"]))


async def provider_set(request: Request):
    ctx = ctx_of(request)
    u = current_user(request)
    prov = request.path_params["provider"]
    creds = Credentials(ctx.db, ctx.secrets, u["id"])
    if request.method == "DELETE":
        creds.revoke(prov)
        ctx.db.audit(u["id"], "provider.revoke", prov)
        return JSONResponse({"ok": True})
    d = await body_json(request)
    secret = str(d.get("secret", "")).strip()
    if len(secret) < 8 or len(secret) > 500:
        return err(400, "Clave vacía o con formato inválido: no se ha modificado la clave existente")
    try:
        creds.set(prov, secret)
    except ValueError as e:
        return err(400, str(e))
    ctx.db.audit(u["id"], "provider.set", prov)
    result = None
    if prov in CHECKABLE:                       # verify immediately: status updates without restarting anything
        import asyncio
        from ..providers.check import check_one
        result = await asyncio.to_thread(check_one, prov, creds.get(prov))
        _store_check(ctx, u["id"], prov, result)
    return JSONResponse({"ok": True, "check": result, "providers": _provider_list(ctx, u["id"])})


async def budget(request: Request):
    ctx = ctx_of(request)
    u = current_user(request)
    from .. import budget as bmod
    if request.method == "PUT":
        d = await body_json(request)
        try:
            bmod.save_settings(ctx, u["id"], d)
        except (ValueError, TypeError) as e:
            return err(400, str(e))
        ctx.db.audit(u["id"], "budget.update", u["id"], **{k: d.get(k) for k in ("monthly_eur", "per_production_eur")})
    month = now_iso()[:7]
    spent = ctx.db.one("SELECT COALESCE(SUM(c.amount_usd),0) s FROM cost_entries c JOIN productions p ON p.id=c.production_id "
                       "WHERE p.owner_id=? AND c.kind='actual' AND substr(c.created_at,1,7)=?", (u["id"], month))["s"]
    n = ctx.db.one("SELECT COUNT(*) n FROM productions WHERE owner_id=? AND substr(created_at,1,7)=?", (u["id"], month))["n"]
    saved = ctx.db.one("SELECT COALESCE(SUM(saved_usd),0) s FROM library_usage lu JOIN library_assets la ON la.id=lu.library_asset_id "
                       "WHERE la.owner_id=? AND substr(lu.created_at,1,7)=?", (u["id"], month))["s"]
    summ = bmod.month_summary(ctx, u["id"])
    fx = summ["eur_usd"]
    return JSONResponse({**summ, "monthly_budget_usd": round(summ["monthly_eur"] * fx, 2), "monthly_budget_eur": summ["monthly_eur"],
                         "default_production_budget_usd": round(summ["per_production_eur"] * fx, 2),
                         "productions": n, "saved_usd": round(saved, 4), "prices": costs.prices()})


# ---------------------------------------------------------------- art direction

async def art_action(request: Request):
    from ..agents import art
    ctx = ctx_of(request)
    u = current_user(request)
    p = _owned_production(request, u)
    act = request.path_params["action"]
    d = await body_json(request)
    try:
        if act == "approve":
            art.approve(ctx, p["id"], str(d.get("proposal_id", "")), d.get("notes"))
        elif act == "revise":
            fb = str(d.get("feedback", "")).strip()
            if len(fb) < 3 and not d.get("combine") and not d.get("reference"):
                return err(400, "Describe qué quieres cambiar")
            art.revise(ctx, p["id"], fb or "Combina las propuestas indicadas", combine=[str(x) for x in d.get("combine") or []][:3],
                       reference=d.get("reference"))
        elif act == "reject":
            art.revise(ctx, p["id"], "El usuario rechaza las tres propuestas: crea tres direcciones completamente distintas a las anteriores. "
                       + str(d.get("feedback", ""))[:1500])
        else:
            raise HTTPException(404, "acción desconocida")
    except ValueError as e:
        return err(409, str(e))
    ctx.db.audit(u["id"], f"art.{act}", p["id"])
    return JSONResponse(orchestrator.overview(ctx, p["id"]))


async def art_reference(request: Request):
    """Upload an artistic reference image (stored in the library, scoped to this project)."""
    ctx = ctx_of(request)
    u = current_user(request)
    p = _owned_production(request, u)
    tmpdir = Path(tempfile.mkdtemp(dir=ctx.settings.work_dir))
    dest = tmpdir / "reference.img"
    total = 0
    with open(dest, "wb") as f:
        async for chunk in request.stream():
            total += len(chunk)
            if total > 25 * 1024 * 1024:
                raise HTTPException(413, "Imagen demasiado grande (máx. 25 MB)")
            f.write(chunk)
    try:
        from PIL import Image
        with Image.open(dest) as im:
            im.verify()
    except Exception:  # noqa: BLE001
        return err(400, "El archivo no es una imagen válida")
    lid, _ = library.add_to_library(ctx, u["id"], dest, kind="image", provider="user_upload", license="user_owned",
                                    tags="referencia artística", description="Referencia artística aportada por el usuario",
                                    project_scope=[p["project_id"]], filename=request.query_params.get("filename", "referencia.jpg"))
    dest.unlink(missing_ok=True)
    return JSONResponse({"library_id": lid}, status_code=201)


# ---------------------------------------------------------------- live studio

async def events_stream(request: Request):
    """Server-Sent Events: real production events. Resumes from Last-Event-ID / ?after=."""
    import asyncio
    from starlette.responses import StreamingResponse
    ctx = ctx_of(request)
    u = current_user(request)
    p = _owned_production(request, u)
    try:
        after = int(request.headers.get("last-event-id") or request.query_params.get("after") or 0)
    except ValueError:
        after = 0
    pid = p["id"]

    async def gen():
        nonlocal after
        idle = 0
        yield "retry: 3000\n\n"
        for _ in range(60 * 25):          # ~25 min per connection; EventSource reconnects automatically
            if await request.is_disconnected():
                break
            rows = ctx.db.all("SELECT id, type, scene, agent, message, created_at FROM production_events WHERE production_id=? AND id>? "
                              "ORDER BY id LIMIT 100", (pid, after))
            for r in rows:
                after = r["id"]
                yield f"id: {r['id']}\nevent: production\ndata: {dumps(r)}\n\n"
            if rows:
                idle = 0
            else:
                idle += 1
                if idle % 15 == 0:
                    yield ": keep-alive\n\n"
            await asyncio.sleep(1)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no", "Connection": "keep-alive"})


async def production_media(request: Request):
    """Serves preview media (proxy, thumbs, sprites) under this production's storage prefix only."""
    ctx = ctx_of(request)
    u = current_user(request)
    p = _owned_production(request, u)
    rel = request.path_params["path"]
    if ".." in rel.split("/"):
        raise HTTPException(400, "ruta inválida")
    key = f"productions/{p['id']}/{rel}"
    try:
        path = ctx.storage.local_path(key)
    except ValueError as e:
        raise HTTPException(400, "ruta inválida") from e
    if not path.exists():
        raise HTTPException(404, "No disponible todavía")
    resp = FileResponse(path)
    resp.headers["Cache-Control"] = "private, max-age=3600"
    return resp


async def scene_frame(request: Request):
    """On-demand frame extraction from a rendered scene (cached, never pre-extracts every frame)."""
    import asyncio
    from ..media.segments import extract_frame
    ctx = ctx_of(request)
    u = current_user(request)
    p = _owned_production(request, u)
    n = int(request.path_params["scene"])
    try:
        t = max(0.0, float(request.query_params.get("t", 0)))
        h = int(request.query_params.get("h", 480))
    except ValueError:
        return err(400, "parámetros inválidos")
    if h not in (360, 480, 720):
        h = 480
    r = ctx.db.one("SELECT output_json FROM production_tasks WHERE production_id=? AND key=? AND status='done'", (p["id"], f"scene:{n}:render"))
    out = loads(r["output_json"]) if r else {}
    src = out.get("path")
    if not src or not Path(src).exists():
        raise HTTPException(404, "Escena aún no renderizada")
    t = min(t, max(0.0, float(out.get("duration") or 0) - 0.05))
    key = f"productions/{p['id']}/frames/s{n:03d}_{out.get('cache_key', 'x')}_{h}_{int(round(t * 1000))}.jpg"
    path = ctx.storage.local_path(key)
    if not path.exists():
        try:
            await asyncio.to_thread(extract_frame, Path(src), path, t, h, ctx.settings.ffmpeg_bin)
        except Exception as e:  # noqa: BLE001
            raise HTTPException(500, "No se pudo extraer el fotograma") from e
    resp = FileResponse(path, media_type="image/jpeg")
    resp.headers["Cache-Control"] = "private, max-age=86400"
    return resp


async def scene_modify(request: Request):
    from ..agents import creative
    ctx = ctx_of(request)
    u = current_user(request)
    p = _owned_production(request, u)
    n = int(request.path_params["scene"])
    d = await body_json(request)
    try:
        if d.get("plan_id"):
            res = creative.apply(ctx, p["id"], str(d["plan_id"]))
            ctx.db.audit(u["id"], "scene.modify", p["id"], scene=n)
            return JSONResponse({"applied": res, "overview": orchestrator.overview(ctx, p["id"])})
        instr = str(d.get("instruction", "")).strip()
        if len(instr) < 4:
            return err(400, "Describe el cambio que quieres en esta escena")
        return JSONResponse(creative.plan(ctx, p["id"], n, instr[:1500]))
    except ValueError as e:
        return err(409, str(e))


async def scene_versions(request: Request):
    from ..agents import creative
    ctx = ctx_of(request)
    u = current_user(request)
    p = _owned_production(request, u)
    n = int(request.path_params["scene"])
    if request.method == "POST":
        d = await body_json(request)
        try:
            creative.restore(ctx, p["id"], n, int(d.get("version", 0)))
        except ValueError as e:
            return err(409, str(e))
        return JSONResponse(orchestrator.overview(ctx, p["id"]))
    return JSONResponse(creative.versions(ctx, p["id"], n))


ROUTES = [
    Route("/api/productions/{prid}/art/reference", art_reference, methods=["PUT"]),
    Route("/api/productions/{prid}/art/{action:str}", art_action, methods=["POST"]),
    Route("/api/productions/{prid}/events", events_stream),
    Route("/api/productions/{prid}/media/{path:path}", production_media),
    Route("/api/productions/{prid}/scenes/{scene:int}/frame", scene_frame),
    Route("/api/productions/{prid}/scenes/{scene:int}/modify", scene_modify, methods=["POST"]),
    Route("/api/productions/{prid}/scenes/{scene:int}/versions", scene_versions, methods=["GET", "POST"]),
    Route("/api/productions/estimate", estimate),
    Route("/api/productions", list_productions, methods=["GET"]),
    Route("/api/productions", create, methods=["POST"]),
    Route("/api/productions/{prid}", detail),
    Route("/api/productions/{prid}/scenes/{scene:int}/regenerate", regenerate, methods=["POST"]),
    Route("/api/productions/{prid}/{action:str}", action, methods=["POST"]),
    Route("/api/library", library_list),
    Route("/api/library/import", library_import, methods=["PUT"]),
    Route("/api/library/{lid}/file", library_file),
    Route("/api/library/{lid}/thumb", library_thumb),
    Route("/api/acquisitions", acquisitions),
    Route("/api/acquisitions/{qid}/dismiss", acquisition_dismiss, methods=["POST"]),
    Route("/api/providers", providers),
    Route("/api/providers/check", provider_check, methods=["POST"]),
    Route("/api/providers/{provider}/check", provider_check, methods=["POST"]),
    Route("/api/providers/{provider}", provider_set, methods=["PUT", "DELETE"]),
    Route("/api/budget", budget, methods=["GET", "PUT"]),
]
