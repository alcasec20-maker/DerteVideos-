"""Derte Intelligence — mandatory market analysis before any paid audiovisual work.

Flow inside a production:
  market_intelligence  → gathers real evidence (YouTube Data API, Wikimedia), predicts audience
                          with the transparent engine, scores the opportunity (DerteScore),
                          computes economics and a publishing strategy; status → "awaiting"
  market_approval gate → the orchestrator does not run it until the user approves
  director … (art direction, production) only start after approval.

Numbers come only from data or the stated cost/RPM model; Claude provides judgements,
strategy and alternatives, never statistics.
"""
from __future__ import annotations

import statistics
from datetime import datetime, timedelta, timezone

from ..db import dumps, loads, new_id, now_iso
from ..intelligence import calibration as calib
from ..intelligence import predict as pred
from ..intelligence import score as sc
from ..providers import market as msrc
from ..providers.llm import compact
from .runtime import Runtime

AGENT = "intelligence"
NICHES = list(sc.NICHE_RPM_MULT)

PLAN_SYSTEM = """Eres Derte Intelligence, analista de mercado de YouTube. Para la idea de documental recibida,
prepara las consultas de investigación: búsquedas de YouTube que encontrarían los documentales que competirían
directamente (en el idioma del canal) e indirectamente (enfoques cercanos), y el término de Wikipedia que mejor mide
el interés público por el tema. No inventes datos."""
PLAN_SCHEMA = {"type": "object", "properties": {
    "topic": {"type": "string"},
    "queries_primary": {"type": "array", "items": {"type": "string"}},
    "queries_secondary": {"type": "array", "items": {"type": "string"}},
    "wikipedia_term": {"type": "string"},
    "wikipedia_term_en": {"type": "string"},
    "niche": {"type": "string", "enum": NICHES},
}}

ANALYSIS_SYSTEM = """Eres Derte Intelligence, estratega de crecimiento orgánico y monetización en YouTube para
documentales. Recibes EVIDENCIA REAL (vídeos comparables con sus estadísticas públicas, interés en Wikipedia,
métricas de competencia), la predicción numérica ya calculada por el motor estadístico y el análisis económico.

Reglas estrictas:
- No inventes estadísticas, cifras de visualizaciones, búsquedas ni ingresos. Si citas un número, debe estar en la evidencia.
- Si la evidencia es escasa o falta una fuente, dilo en tus valoraciones.
- Las puntuaciones cualitativas (0-100) son tu juicio razonado; justifícalas en una frase concreta.
- Títulos y miniaturas honestos: nada de clickbait engañoso, promesas falsas ni imágenes que no aparezcan en el vídeo.
  Evita prácticas que perjudiquen la monetización (contenido repetitivo, reutilizado sin aporte, temas no aptos).
- Alternativas: 3 temáticas relacionadas con mejor oportunidad según la evidencia (o variaciones de enfoque).
- La estrategia se transmitirá a guion, dirección artística, narración y montaje: sé concreto y accionable.
Responde en español."""
ANALYSIS_SCHEMA = {"type": "object", "properties": {
    "summary": {"type": "string"},
    "audience": {"type": "object", "properties": {"profile": {"type": "string"}, "language": {"type": "string"},
                                                   "geography": {"type": "string"}}},
    "assessments": {"type": "object", "properties": {k: {"type": "string"} for k in (
        "trend", "demand", "competition", "saturation", "similar_performance", "viral_potential", "seasonality",
        "future_relevance", "monetization", "data_limitations")}},
    "differentiation": {"type": "array", "items": {"type": "string"}},
    "qualitative": {"type": "object", "properties": {k: {"type": "object", "properties": {
        "score": {"type": "integer"}, "reason": {"type": "string"}}} for k in ("originality", "retention", "commercial", "differentiation")}},
    "alternatives": {"type": "array", "items": {"type": "object", "properties": {"topic": {"type": "string"}, "why": {"type": "string"}}}},
    "strategy": {"type": "object", "properties": {
        "titles": {"type": "array", "items": {"type": "string"}},
        "thumbnails": {"type": "array", "items": {"type": "object", "properties": {
            "concept": {"type": "string"}, "composition": {"type": "string"}, "text_overlay": {"type": "string"}}}},
        "description": {"type": "string"},
        "keywords": {"type": "array", "items": {"type": "string"}},
        "structure": {"type": "array", "items": {"type": "object", "properties": {
            "part": {"type": "string"}, "minutes": {"type": "number"}, "purpose": {"type": "string"}}}},
        "hook_30s": {"type": "string"},
        "recommended_duration_min": {"type": "number"},
        "retention_strategy": {"type": "array", "items": {"type": "string"}},
        "key_moments": {"type": "array", "items": {"type": "string"}},
        "shorts": {"type": "array", "items": {"type": "object", "properties": {
            "title": {"type": "string"}, "moment": {"type": "string"}, "hook": {"type": "string"}}}},
        "publishing": {"type": "object", "properties": {"timing": {"type": "string"}, "cadence": {"type": "string"},
                                                         "playlists": {"type": "string"}, "community": {"type": "string"}}},
    }},
}}

SOURCE_LABELS = {"youtube": "YouTube Data API v3", "wikimedia": "Wikimedia Pageviews API",
                 "google_trends": "Google Trends", "own_channel": "Tu canal (estadísticas públicas)"}


# ---------------------------------------------------------------- settings

def get_settings(ctx, user_id: str) -> dict:
    r = ctx.db.one("SELECT * FROM intel_settings WHERE user_id=?", (user_id,))
    d = dict(r) if r else {"channel_mode": "nuevo", "channel_id": None, "subscribers": None, "monetized": 0, "language": "es",
                           "region": "ES", "weights_json": "{}", "rpm_json": "{}", "analysis_eur": 1.0}
    yt = ctx.db.one("SELECT scopes FROM provider_credentials WHERE user_id=? AND provider='youtube_oauth' AND status='connected'", (user_id,))
    return {"channel_mode": d["channel_mode"], "channel_id": d["channel_id"], "subscribers": d["subscribers"],
            "monetized": bool(d["monetized"]), "language": d["language"], "region": d["region"],
            "weights": {**sc.DEFAULT_WEIGHTS, **loads(d["weights_json"])}, "weight_rationale": sc.WEIGHT_RATIONALE,
            "weight_labels": sc.LABELS, "rpm": loads(d["rpm_json"]) or {}, "rpm_defaults": sc.DEFAULT_RPM,
            "analysis_eur": d["analysis_eur"],
            "youtube_connected": bool(yt), "youtube_monetary": bool(yt and msrc.MONETARY_SCOPE in (yt["scopes"] or "")),
            "oauth_available": msrc.oauth_config() is not None}


def save_settings(ctx, user_id: str, d: dict) -> dict:
    cur = get_settings(ctx, user_id)
    mode = d.get("channel_mode", cur["channel_mode"])
    if mode not in ("nuevo", "consolidado"):
        raise ValueError("Tipo de canal inválido")
    subs = d.get("subscribers", cur["subscribers"])
    subs = int(subs) if subs not in (None, "") else None
    if subs is not None and not 0 <= subs <= 500_000_000:
        raise ValueError("Suscriptores fuera de rango")
    ch = (d.get("channel_id", cur["channel_id"]) or "").strip() or None
    if ch and not (ch.startswith("UC") and len(ch) == 24):
        raise ValueError("El ID de canal debe empezar por UC y tener 24 caracteres (YouTube Studio → Configuración → Canal)")
    w = {**cur["weights"]}
    for k, v in (d.get("weights") or {}).items():
        if k in sc.DEFAULT_WEIGHTS:
            v = float(v)
            if not 0 <= v <= 1:
                raise ValueError(f"Peso de {k} fuera de rango (0–1)")
            w[k] = v
    if sum(w.values()) <= 0:
        raise ValueError("Al menos un peso debe ser mayor que cero")
    rpm = d.get("rpm", cur["rpm"]) or {}
    for lang, t in rpm.items():
        if not all(0 <= float(t.get(k, 0)) <= 100 for k in ("low", "mid", "high")):
            raise ValueError("RPM fuera de rango")
    ae = float(d.get("analysis_eur", cur["analysis_eur"]))
    if not 0.1 <= ae <= 20:
        raise ValueError("Presupuesto del análisis fuera de rango (0,10–20 €)")
    ctx.db.execute(
        "INSERT INTO intel_settings (user_id, channel_mode, channel_id, subscribers, monetized, language, region, weights_json, rpm_json, "
        "analysis_eur, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET channel_mode=excluded.channel_mode, "
        "channel_id=excluded.channel_id, subscribers=excluded.subscribers, monetized=excluded.monetized, language=excluded.language, "
        "region=excluded.region, weights_json=excluded.weights_json, rpm_json=excluded.rpm_json, analysis_eur=excluded.analysis_eur, "
        "updated_at=excluded.updated_at",
        (user_id, mode, ch, subs, int(bool(d.get("monetized", cur["monetized"]))), (d.get("language") or cur["language"])[:5],
         (d.get("region") or cur["region"])[:2].upper(), dumps(w), dumps(rpm), ae, now_iso()))
    return get_settings(ctx, user_id)


# ---------------------------------------------------------------- task: market_intelligence

def _market(rt: Runtime) -> dict:
    return rt.state().get("market") or {}


def _demand(series: list[dict]) -> dict:
    if not series:
        return {}
    vals = [s["views"] for s in series]
    last12 = vals[-12:]
    out = {"monthly_avg": statistics.mean(last12), "months": len(vals), "series": series}
    if len(vals) >= 12:
        a, b = statistics.mean(vals[-12:-6]), statistics.mean(vals[-6:])
        out["trend_pct"] = round((b - a) / a * 100, 1) if a else None
    if len(vals) >= 24:
        by_m: dict[str, list[int]] = {}
        for s in series:
            by_m.setdefault(s["month"][4:6], []).append(s["views"])
        avg = statistics.mean(vals)
        idx = {m: round(statistics.mean(v) / avg, 2) for m, v in by_m.items()} if avg else {}
        out["seasonality_index"] = dict(sorted(idx.items()))
        peak = max(idx.items(), key=lambda x: x[1]) if idx else None
        out["seasonal_peak"] = {"month": peak[0], "index": peak[1]} if peak and peak[1] >= 1.25 else None
    return out


def _collect(rt: Runtime, plan: dict, st: dict, hb) -> dict:
    srcs = msrc.build(rt.ctx.db, rt.creds)
    sources: dict = {}
    comparables, own, search_totals, channel_info = [], [], [], {}
    now = datetime.now(timezone.utc)
    yt = srcs.get("youtube")
    if yt is None:
        sources["youtube"] = {"ok": False, "label": SOURCE_LABELS["youtube"],
                              "error": "Sin YOUTUBE_API_KEY: no hay datos de competencia ni de rendimiento de vídeos similares"}
    else:
        try:
            ids: list[str] = []
            qs = (plan.get("queries_primary") or [])[:2] + (plan.get("queries_secondary") or [])[:1]
            for i, q in enumerate(qs):
                hb(0.15 + 0.1 * i, f"buscando competencia en YouTube: «{q}»")
                r = yt.search(q, lang=st["language"][:2], region=st["region"], max_results=25)
                search_totals.append(r["total_results"] or 0)
                ids += r["ids"]
            ids = list(dict.fromkeys(ids))[:75]
            hb(0.45, f"estadísticas de {len(ids)} vídeos")
            vids = [v for v in yt.videos(ids) if (v.get("duration_s") or 0) >= 180]     # exclude Shorts/teasers
            chans = yt.channels([v["channel_id"] for v in vids])
            for v in vids:
                ch = chans.get(v["channel_id"], {})
                if v.get("published_at"):
                    v["age_days"] = round(pred.age_days(v["published_at"], now), 1)
                v["channel_subscribers"] = ch.get("subscribers")
                comparables.append(v)
            if st.get("channel_id"):
                hb(0.55, "historial de tu canal")
                mine = yt.channels([st["channel_id"]]).get(st["channel_id"])
                if mine:
                    channel_info = {"title": mine["title"], "subscribers": mine["subscribers"], "videos": mine["videos"]}
                    if mine.get("uploads"):
                        up = yt.recent_uploads(mine["uploads"], 20)
                        for v in yt.videos(up):
                            if v.get("published_at") and (v.get("duration_s") or 0) >= 180:
                                v["age_days"] = round(pred.age_days(v["published_at"], now), 1)
                                own.append(v)
                    sources["own_channel"] = {"ok": True, "label": SOURCE_LABELS["own_channel"], "items": len(own)}
            sources["youtube"] = {"ok": True, "label": SOURCE_LABELS["youtube"], "items": len(comparables),
                                  "quota_units": yt.units_used, "fetched_at": now_iso()}
        except msrc.SourceUnavailable as e:
            sources["youtube"] = {"ok": False, "label": SOURCE_LABELS["youtube"], "error": str(e)}
    demand, wiki = {}, None
    wm = srcs.get("wikimedia")
    try:
        lang = st["language"][:2]
        hb(0.6, "interés público histórico (Wikipedia)")
        title = wm.find_article(plan.get("wikipedia_term") or plan["topic"], lang) if wm else None
        if title:
            series = wm.monthly_views(title, lang)
            demand = _demand(series)
            wiki = {"title": title, "lang": lang, "url": f"https://{lang}.wikipedia.org/wiki/{title.replace(' ', '_')}"}
        sources["wikimedia"] = {"ok": bool(demand), "label": SOURCE_LABELS["wikimedia"],
                                **({"article": wiki} if wiki else {"error": "sin artículo relevante o sin datos"})}
    except Exception as e:  # noqa: BLE001 — network/HTTP errors become a reported limitation
        sources["wikimedia"] = {"ok": False, "label": SOURCE_LABELS["wikimedia"], "error": f"no disponible ({type(e).__name__})"}
    sources["google_trends"] = {"ok": False, "label": SOURCE_LABELS["google_trends"], "penalize": False,
                                "error": "Google no ofrece una API pública general de Trends; no se usa scraping. "
                                         "El interés histórico se mide con Wikipedia."}
    return {"sources": sources, "comparables": comparables, "own": own, "search_totals": search_totals,
            "demand": demand, "wiki": wiki, "channel_info": channel_info}


def market_intelligence(rt: Runtime, task: dict, hb) -> dict:
    from . import orchestrator
    ctx = rt.ctx
    inp = task.get("input") or {}
    st = get_settings(ctx, rt.owner)
    m = _market(rt)
    rnd = int(m.get("round", 0)) + 1
    m.update({"round": rnd, "status": "running", "feedback": inp.get("feedback")})
    rt.set_state("market", m)
    idea = rt.prod["command"]
    rt.event("market_started", f"Derte Intelligence · análisis de mercado (ronda {rnd})", agent=AGENT)

    hb(0.05, "planificando la investigación")
    plan = rt.llm(AGENT, system=PLAN_SYSTEM, tool="research_plan", schema=PLAN_SCHEMA, task_id=task["id"], max_tokens=1500,
                  prompt={"idea": idea, "indicaciones_usuario": inp.get("feedback"), "idioma_canal": st["language"], "region": st["region"]})
    ev = _collect(rt, plan, st, hb)

    channel = {"mode": st["channel_mode"],
               "subscribers": (ev["channel_info"].get("subscribers") if ev["channel_info"] else None) or st["subscribers"] or 0}
    factors = calib.factors(ctx.db, rt.owner)
    cal = calib.report(ctx.db, rt.owner)
    hb(0.7, "calculando escenarios de audiencia")
    prediction = pred.predict(ev["comparables"], channel, ev["own"], calibration=factors)
    unc = pred.uncertainty(prediction, {k: v for k, v in ev["sources"].items() if v.get("penalize", True)},
                           calibration_n=cal["total_pairs"])

    o = rt.spec.get("overrides", {})
    _, avail = orchestrator.preflight(ctx, rt.owner)
    est = orchestrator.estimate(idea, {"resolution": o.get("resolution", "4k"), "fps": o.get("fps", 24)}, avail,
                                duration_s=o.get("duration_s") or 660)
    from ..providers.openai_suite import PRICE
    sketches_usd = 9 * PRICE["image_medium"] if "image" in avail["generators"] else 0.0
    from .. import library
    matches = library.search(ctx, rt.owner, f"{plan['topic']} {' '.join(plan.get('queries_primary', [])[:1])}", limit=40, min_score=0.12)
    shots = max(4, int(est["duration_s"] / 6))
    reuse_n = min(len(matches), int(shots * 0.5))
    reuse_savings = round(reuse_n * PRICE["image_high"] * 0.2, 2) if "image" in avail["generators"] else 0.0
    rpm = sc.rpm_for(st["language"], plan.get("niche", "otro"), st["rpm"])
    econ = sc.economics(estimate=est, preproduction_usd=sketches_usd, analysis_usd=rt.spent(AGENT), reuse_savings_usd=reuse_savings,
                        prediction=prediction, rpm=rpm, monetized=st["monetized"])

    top = sorted(ev["comparables"], key=lambda v: -(v.get("views") or 0))[:25]
    hb(0.8, "valorando oportunidad y diseñando la estrategia")
    analysis = rt.llm(AGENT, system=ANALYSIS_SYSTEM, tool="market_report", schema=ANALYSIS_SCHEMA, task_id=task["id"], max_tokens=9000,
                      prompt=compact({
                          "idea": idea, "indicaciones_usuario": inp.get("feedback"), "nicho": plan.get("niche"),
                          "canal": {"tipo": st["channel_mode"], "suscriptores": channel["subscribers"], "monetizado": st["monetized"],
                                    "idioma": st["language"], "region": st["region"], "videos_propios_analizados": len(ev["own"])},
                          "evidencia": {
                              "comparables": [{"titulo": v["title"], "canal": v["channel_title"], "suscriptores_canal": v.get("channel_subscribers"),
                                               "visualizaciones": v.get("views"), "antiguedad_dias": v.get("age_days"),
                                               "duracion_min": round((v.get("duration_s") or 0) / 60, 1)} for v in top],
                              "resultados_busqueda_aprox": ev["search_totals"],
                              "interes_wikipedia": {k: ev["demand"].get(k) for k in ("monthly_avg", "trend_pct", "seasonal_peak", "months")} if ev["demand"] else None,
                              "fuentes_no_disponibles": [v["label"] + ": " + v.get("error", "") for v in ev["sources"].values() if not v.get("ok")]},
                          "prediccion_motor": {k: prediction.get(k) for k in ("sufficient", "reason", "v365", "cohort_rule", "cohort_size")},
                          "economia": {k: econ.get(k) for k in ("total_usd", "breakeven_views", "monetization_note")},
                          "duracion_prevista_min": round(est["duration_s"] / 60, 1)}))

    comps = sc.components(comparables=ev["comparables"], demand=ev["demand"], search_totals=ev["search_totals"],
                          qualitative=analysis.get("qualitative", {}), cost_usd=econ["total_usd"], budget_usd=rt.budget,
                          reuse_matches=reuse_n, shots=shots, rpm_mid=rpm["mid"], monetized=st["monetized"])
    dscore = sc.score(comps, st["weights"])
    if not prediction.get("sufficient") and dscore["value"] >= 80:
        dscore["recommendation"] = "Producción recomendable"
        dscore["capped"] = "Limitado a «recomendable»: no hay datos suficientes para una predicción numérica fiable."
    report = {
        "idea": idea, "topic": plan["topic"], "niche": plan.get("niche"), "plan": plan, "round": rnd,
        "score": dscore, "components": {k: {**v, "label": sc.LABELS[k], "weight": dscore["weights"].get(k, 0)} for k, v in comps.items()},
        "prediction": prediction, "uncertainty": unc, "calibration": cal, "economics": econ,
        "analysis": {k: analysis.get(k) for k in ("summary", "audience", "assessments", "differentiation", "alternatives")},
        "strategy": analysis.get("strategy", {}),
        "competition": {"search_totals": ev["search_totals"], "top": [
            {k: v.get(k) for k in ("title", "channel_title", "channel_subscribers", "views", "age_days", "duration_s", "url", "published_at")}
            for v in top]},
        "demand": ev["demand"], "wiki": ev["wiki"], "channel": {**channel, **ev["channel_info"], "monetized": st["monetized"]},
        "sources": ev["sources"],
        "methodology": pred.__doc__.strip(),
        "hypotheses": [
            "Perfil de acumulación de visualizaciones S(t) para documentales: supuesto configurable, corregido con tus resultados reales.",
            "RPM por idioma y temática: supuestos editables en Ajustes → Inteligencia, no datos.",
            "Las cifras de resultados de búsqueda de YouTube son aproximadas (la propia API las da como estimación).",
            "Las valoraciones de originalidad, retención, atractivo comercial y diferenciación son juicio cualitativo de IA."],
        "updated_at": now_iso(), "model_version": pred.MODEL_VERSION,
    }
    aid = new_id("mka_")
    ctx.db.insert("market_analyses", {
        "id": aid, "owner_id": rt.owner, "production_id": rt.pid, "round": rnd, "idea": idea, "status": "done",
        "context_json": dumps({"settings": {k: st[k] for k in ("channel_mode", "subscribers", "monetized", "language", "region")},
                               "feedback": inp.get("feedback")}),
        "data_json": dumps({"comparables": ev["comparables"], "own": ev["own"], "demand": ev["demand"]}),
        "report_json": dumps(report), "score": dscore["value"], "recommendation": dscore["recommendation"],
        "confidence": unc["confidence"], "model_version": pred.MODEL_VERSION, "cost_usd": round(rt.spent(AGENT), 4),
        "decision": None, "created_at": now_iso(), "finished_at": now_iso()})
    if prediction.get("sufficient"):
        for i, h in enumerate(pred.HORIZONS):
            ctx.db.insert("predictions", {"id": new_id("pdn_"), "analysis_id": aid, "production_id": rt.pid, "owner_id": rt.owner,
                                          "horizon_days": h, "pessimistic": prediction["curves"]["pessimistic"][i]["views"],
                                          "intermediate": prediction["curves"]["intermediate"][i]["views"],
                                          "optimistic": prediction["curves"]["optimistic"][i]["views"],
                                          "calibration_factor": factors.get(h, 1.0), "model_version": pred.MODEL_VERSION,
                                          "created_at": now_iso()})
    m = _market(rt)
    m.update({"status": "awaiting", "analysis_id": aid, "score": dscore["value"], "recommendation": dscore["recommendation"]})
    rt.set_state("market", m)
    rt.event("market_ready", f"Informe de mercado listo · DerteScore {dscore['value']} · {dscore['recommendation']}", agent=AGENT)
    ctx.db.notify(rt.owner, "market_ready", "Informe de mercado listo",
                  f"DerteScore {dscore['value']}/100 · {dscore['recommendation']}. Revisa y aprueba antes de producir.",
                  link=f"/#/production/{rt.pid}")
    return {"analysis_id": aid, "score": dscore["value"]}


def market_approval(rt: Runtime, task: dict, hb) -> dict:
    m = _market(rt)
    if m.get("status") != "approved":
        raise RuntimeError("análisis de mercado no aprobado")
    return {"approved": m.get("approved")}


# ---------------------------------------------------------------- user decisions

def _current(ctx, pid: str) -> tuple[Runtime, dict]:
    rt = Runtime(ctx, pid)
    m = _market(rt)
    if m.get("status") != "awaiting":
        raise ValueError("No hay un informe de mercado pendiente de decisión")
    return rt, m


def approve(ctx, pid: str, *, title: str | None = None, notes: str | None = None) -> None:
    from . import orchestrator
    rt, m = _current(ctx, pid)
    a = ctx.db.one("SELECT report_json FROM market_analyses WHERE id=?", (m["analysis_id"],))
    rep = loads(a["report_json"])
    strategy = rep.get("strategy") or {}
    chosen = (title or "").strip()[:150] or None
    m.update({"status": "approved", "approved": {"analysis_id": m["analysis_id"], "title": chosen, "notes": (notes or "")[:2000], "at": now_iso()}})
    rt.set_state("market", m)
    ctx.db.execute("UPDATE market_analyses SET decision='approved' WHERE id=?", (m["analysis_id"],))
    spec = {**rt.spec, "market": {"analysis_id": m["analysis_id"], "strategy": strategy, "chosen_title": chosen,
                                   "notes": (notes or "")[:2000], "score": rep["score"]["value"], "niche": rep.get("niche")}}
    ctx.db.execute("UPDATE productions SET spec_json=?, updated_at=? WHERE id=?", (dumps(spec), now_iso(), pid))
    rt.event("market_approved", "Propuesta aprobada · comienza la preproducción artística", agent=AGENT)
    from . import director_agent
    director_agent.maybe_turn(ctx, pid, "aprobacion_comercial",
                              "El usuario ha aprobado el análisis de mercado" + (f" con el título «{chosen}»" if chosen else "") +
                              ". Consulta el estado y la estrategia (dv_production_status, dv_read strategy) y deja tus indicaciones "
                              "de dirección para el resto de la producción con dv_note. La dirección artística la aprobará el usuario.")
    blockers, _ = orchestrator.preflight(ctx, rt.owner, stage="production")      # narration etc. needed from here on
    if blockers:
        orchestrator._block(ctx, pid, blockers)
        return
    orchestrator.advance(ctx, pid)


def modify(ctx, pid: str, *, instruction: str, new_idea: str | None = None) -> None:
    from . import orchestrator
    rt, m = _current(ctx, pid)
    instruction = (instruction or "").strip()
    if len(instruction) < 4 and not new_idea:
        raise ValueError("Describe la modificación")
    ctx.db.execute("UPDATE market_analyses SET decision='modified' WHERE id=?", (m["analysis_id"],))
    if new_idea and len(new_idea.strip()) >= 10:
        ctx.db.execute("UPDATE productions SET command=?, updated_at=? WHERE id=?", (new_idea.strip()[:6000], now_iso(), pid))
    m["status"] = "queued"
    rt.set_state("market", m)
    ctx.db.execute("UPDATE production_tasks SET status='pending', attempts=0, input_json=? WHERE production_id=? AND key='market_intelligence'",
                   (dumps({"feedback": instruction[:3000]}), pid))
    rt.event("market_revision", "Nuevo análisis con tus modificaciones", agent=AGENT)
    orchestrator.advance(ctx, pid)


def reject(ctx, pid: str) -> None:
    from . import orchestrator
    rt, m = _current(ctx, pid)
    ctx.db.execute("UPDATE market_analyses SET decision='rejected' WHERE id=?", (m["analysis_id"],))
    m["status"] = "rejected"
    rt.set_state("market", m)
    rt.event("market_rejected", "Propuesta descartada antes de producir: sin gasto audiovisual", agent=AGENT)
    orchestrator.cancel(ctx, pid)


# ---------------------------------------------------------------- publication follow-up

def link_video(ctx, pid: str, owner_id: str, url: str) -> dict:
    vid = msrc.parse_video_id(url)
    if not vid:
        raise ValueError("Enlace o ID de YouTube no válido")
    now = now_iso()
    ctx.db.execute("INSERT INTO published_videos (production_id, owner_id, youtube_video_id, linked_at) VALUES (?,?,?,?) "
                   "ON CONFLICT(production_id) DO UPDATE SET youtube_video_id=excluded.youtube_video_id, linked_at=excluded.linked_at, "
                   "published_at=NULL, last_error=NULL", (pid, owner_id, vid, now))
    schedule_followup(ctx, pid, owner_id, now)
    return {"youtube_video_id": vid}


def schedule_followup(ctx, pid: str, owner_id: str, at: str) -> None:
    pending = ctx.db.one("SELECT id FROM jobs WHERE type='intel_followup' AND status='queued' "
                         "AND json_extract(payload_json,'$.production_id')=?", (pid,))
    if pending:
        ctx.db.execute("UPDATE jobs SET run_after=? WHERE id=? AND status='queued'", (at, pending["id"]))
    else:
        ctx.queue.enqueue("intel_followup", {"production_id": pid}, owner_id=owner_id, priority=1, max_attempts=3, run_after=at)
    ctx.db.execute("UPDATE published_videos SET next_check_at=? WHERE production_id=?", (at, pid))


def _yt_oauth(ctx, owner_id: str):
    cfg = msrc.oauth_config()
    r = ctx.db.one("SELECT token_ciphertext, scopes FROM provider_credentials WHERE user_id=? AND provider='youtube_oauth' AND status='connected'",
                   (owner_id,))
    if not cfg or not r:
        return None, False
    return msrc.YouTubeAnalytics(cfg[0], cfg[1], ctx.secrets.decrypt(r["token_ciphertext"])), msrc.MONETARY_SCOPE in (r["scopes"] or "")


def followup(ctx, job: dict, hb) -> dict:
    """Job 'intel_followup': snapshot the published video's real results and schedule the next horizon."""
    from ..credentials import Credentials
    pid = job["payload"]["production_id"]
    pv = ctx.db.one("SELECT * FROM published_videos WHERE production_id=?", (pid,))
    if not pv:
        return {"skipped": "sin vídeo vinculado"}
    owner = pv["owner_id"]
    srcs = msrc.build(ctx.db, Credentials(ctx.db, ctx.secrets, owner))
    yt = srcs.get("youtube")
    if yt is None:
        ctx.db.execute("UPDATE published_videos SET last_error=? WHERE production_id=?",
                       ("Falta YOUTUBE_API_KEY para leer las estadísticas públicas del vídeo", pid))
        return {"skipped": "sin YOUTUBE_API_KEY"}
    try:
        s = yt.video_stats_live(pv["youtube_video_id"])
    except msrc.SourceUnavailable as e:
        ctx.db.execute("UPDATE published_videos SET last_error=? WHERE production_id=?", (str(e)[:300], pid))
        schedule_followup(ctx, pid, owner, (datetime.now(timezone.utc) + timedelta(hours=6)).isoformat(timespec="milliseconds"))
        return {"retry": str(e)}
    if not s:
        ctx.db.execute("UPDATE published_videos SET last_error=? WHERE production_id=?", ("Vídeo no encontrado o privado", pid))
        return {"skipped": "vídeo no encontrado"}
    if not pv["published_at"]:
        ctx.db.execute("UPDATE published_videos SET published_at=?, channel_id=?, title=? WHERE production_id=?",
                       (s["published_at"], s["channel_id"], s["title"], pid))
    published = pv["published_at"] or s["published_at"]
    age = pred.age_days(published)
    horizon = next((h for h in pred.HORIZONS if abs(age - h) <= max(0.5, h * 0.15)), None)
    analytics, source = {}, "youtube_data_api"
    yta, monetary = _yt_oauth(ctx, owner)
    if yta:
        try:
            analytics = yta.video_metrics(pv["youtube_video_id"], published, monetary)
            source = "youtube_analytics"
        except msrc.SourceUnavailable as e:
            analytics = {"error": str(e)}
    ctx.db.insert("video_outcomes", {"id": new_id("vo_"), "production_id": pid, "owner_id": owner, "youtube_video_id": pv["youtube_video_id"],
                                     "horizon_days": horizon, "age_days": round(age, 2), "views": s["views"], "likes": s["likes"],
                                     "comments": s["comments"], "analytics_json": dumps(analytics), "source": source, "fetched_at": now_iso()})
    ctx.db.execute("UPDATE published_videos SET last_error=NULL WHERE production_id=?", (pid,))
    nxt = next((h for h in pred.HORIZONS if h > age + 0.25), None)
    if nxt:
        at = datetime.fromisoformat(published.replace("Z", "+00:00")) + timedelta(days=nxt, hours=1)
        schedule_followup(ctx, pid, owner, at.isoformat(timespec="milliseconds"))
    else:
        ctx.db.execute("UPDATE published_videos SET next_check_at=NULL WHERE production_id=?", (pid,))
    return {"views": s["views"], "age_days": round(age, 2), "horizon": horizon}


def performance(ctx, pid: str) -> dict:
    a = ctx.db.one("SELECT id FROM market_analyses WHERE production_id=? AND decision='approved' ORDER BY created_at DESC LIMIT 1", (pid,))
    preds = ctx.db.all("SELECT horizon_days, pessimistic, intermediate, optimistic, calibration_factor FROM predictions "
                       "WHERE analysis_id=? ORDER BY horizon_days", (a["id"],)) if a else []
    outs = ctx.db.all("SELECT horizon_days, age_days, views, likes, comments, analytics_json, source, fetched_at FROM video_outcomes "
                      "WHERE production_id=? ORDER BY fetched_at", (pid,))
    pv = ctx.db.one("SELECT youtube_video_id, published_at, title, next_check_at, last_error FROM published_videos WHERE production_id=?", (pid,))
    for o in outs:
        o["analytics"] = loads(o.pop("analytics_json"))
    return {"published": pv, "predictions": preds, "outcomes": outs}
