"""Derte Intelligence: prediction engine, calibration, scoring, the mandatory market gate,
and publication follow-up. Offline doubles only — no network, no credits."""
from datetime import datetime, timedelta, timezone

import pytest

from dertevideos.db import dumps, loads, new_id, now_iso
from dertevideos.intelligence import calibration as calib
from dertevideos.intelligence import predict as pred
from dertevideos.intelligence import score as sc
from dertevideos.jobs.worker import process_one

from test_production import _drain, _user_project  # noqa: F401  (fixtures imported below)
from test_production import fakes, market_fakes  # noqa: F401


def _cmp(n, subs, base=1000, age0=30):
    return [{"views": base * (i + 1), "age_days": age0 + i * 10, "channel_subscribers": subs} for i in range(n)]


# ---------------------------------------------------------------- unit: prediction

def test_new_channel_never_uses_large_creators():
    comps = _cmp(8, 3_000) + _cmp(8, 5_000_000, base=10_000_000)
    p = pred.predict(comps, {"mode": "nuevo", "subscribers": 0})
    assert p["sufficient"] and p["cohort_size"] == 8
    assert p["v365"]["optimistic"] < 1_000_000          # the 10M-view giants were excluded
    curves = p["curves"]
    for name in ("pessimistic", "intermediate", "optimistic"):
        vals = [x["views"] for x in curves[name]]
        assert vals == sorted(vals) and [x["day"] for x in curves[name]] == pred.HORIZONS
    d365 = {n: curves[n][-1]["views"] for n in curves}
    assert d365["pessimistic"] <= d365["intermediate"] <= d365["optimistic"]


def test_insufficient_data_produces_no_curve():
    p = pred.predict(_cmp(3, 2_000), {"mode": "nuevo", "subscribers": 0})
    assert not p["sufficient"] and p["curves"] is None and "insuficientes" in p["reason"]
    u = pred.uncertainty(p, {})
    assert u["confidence"] == 0 and u["level"] == "sin predicción"


def test_established_channel_scales_by_views_per_subscriber():
    comps = _cmp(10, 50_000, base=5_000)
    small = pred.predict(comps, {"mode": "consolidado", "subscribers": 20_000})
    large = pred.predict(comps, {"mode": "consolidado", "subscribers": 200_000})
    assert small["sufficient"] and large["sufficient"]
    assert large["v365"]["intermediate"] == pytest.approx(small["v365"]["intermediate"] * 10, rel=0.02)


def test_calibration_factor_applied_per_horizon():
    comps = _cmp(10, 2_000)
    a = pred.predict(comps, {"mode": "nuevo"})
    b = pred.predict(comps, {"mode": "nuevo"}, calibration={30: 2.0})
    i30 = pred.HORIZONS.index(30)
    assert b["curves"]["intermediate"][i30]["views"] == pytest.approx(a["curves"]["intermediate"][i30]["views"] * 2, rel=0.01)
    assert b["curves"]["intermediate"][-1]["views"] == a["curves"]["intermediate"][-1]["views"]


# ---------------------------------------------------------------- unit: score + economics

def test_score_redistributes_missing_components_and_labels():
    comps = {"demand": {"value": 90, "source": "datos", "why": ""}, "cost": {"value": 30, "source": "estimación", "why": ""}}
    s = sc.score(comps, {k: 0.1 for k in sc.DEFAULT_WEIGHTS})
    assert s["value"] == 60 and s["recommendation"] == "Producción viable con modificaciones"
    assert {e["key"] for e in s["excluded"]} == set(sc.DEFAULT_WEIGHTS) - {"demand", "cost"}
    assert "No es una probabilidad" in s["note"]


def test_economics_unmonetised_channel_earns_nothing():
    p = pred.predict(_cmp(10, 2_000), {"mode": "nuevo"})
    rpm = sc.rpm_for("es", "historia")
    e = sc.economics(estimate={"total": 20.0, "lines": {}}, preproduction_usd=1.0, analysis_usd=0.2, reuse_savings_usd=0.5,
                     prediction=p, rpm=rpm, monetized=False)
    assert e["total_usd"] == pytest.approx(20.7)
    assert all(v["revenue_365_usd"] == 0 and v["hypothetical_revenue_365_usd"] > 0 for v in e["scenarios"].values())
    assert "no está monetizado" in e["monetization_note"]
    assert e["breakeven_views"]["mid"] == pytest.approx(20.7 / rpm["mid"] * 1000, rel=0.01)


# ---------------------------------------------------------------- integration: mandatory gate

def test_market_gate_blocks_production_until_approval(ctx, fakes):
    from dertevideos.agents import market
    uid, proj = _user_project(ctx)
    pid = orchestrator_create(ctx, uid, proj)
    _drain(ctx, approve=False)
    o = overview(ctx, pid)
    assert o["market"]["status"] == "awaiting"
    keys = {t["key"]: t["status"] for t in o["tasks"]}
    assert keys["market_intelligence"] == "done" and keys["market_approval"] == "pending" and keys["director"] == "pending"
    assert "production_spec" not in fakes.calls and "art_direction" not in fakes.calls     # nothing else ran
    rep = o["market"]["report"]
    assert rep["prediction"]["sufficient"] and rep["score"]["value"] > 0
    assert rep["sources"]["youtube"]["ok"] and rep["sources"]["wikimedia"]["ok"] and not rep["sources"]["google_trends"]["ok"]
    assert rep["prediction"]["cohort_size"] < 24          # large channels excluded for a new channel
    assert len(rep["strategy"]["titles"]) == 5 and rep["economics"]["total_usd"] > 0
    assert ctx.db.one("SELECT COUNT(*) n FROM predictions WHERE production_id=?", (pid,))["n"] == len(pred.HORIZONS)
    spent = {r["agent"] for r in ctx.db.all("SELECT DISTINCT agent FROM cost_entries WHERE production_id=?", (pid,))}
    assert spent <= {"intelligence"}                       # no paid audiovisual work before approval

    market.modify(ctx, pid, instruction="Enfócalo en la vida cotidiana")
    _drain(ctx, approve=False)
    o = overview(ctx, pid)
    assert o["market"]["round"] == 2 and len(o["market"]["history"]) == 2
    assert loads(ctx.db.one("SELECT context_json FROM market_analyses WHERE production_id=? AND round=2", (pid,))["context_json"])["feedback"]

    market.approve(ctx, pid, title="El último día de Roma", notes="tono sobrio")
    _drain(ctx, approve=False, limit=40)
    spec = overview(ctx, pid)["spec"]
    assert spec["market"]["strategy"]["hook_30s"] and spec["director"]["title"] == "El último día de Roma"
    assert "estrategia_mercado" in fakes.prompts["production_spec"]
    assert "art_direction" in fakes.calls                 # artistic pre-production follows approval


def test_market_reject_cancels_without_audiovisual_spend(ctx, fakes):
    from dertevideos.agents import market
    uid, proj = _user_project(ctx)
    pid = orchestrator_create(ctx, uid, proj)
    _drain(ctx, approve=False)
    market.reject(ctx, pid)
    assert ctx.db.one("SELECT status FROM productions WHERE id=?", (pid,))["status"] == "cancelled"
    assert ctx.db.one("SELECT decision FROM market_analyses WHERE production_id=?", (pid,))["decision"] == "rejected"
    with pytest.raises(ValueError):
        market.approve(ctx, pid)


def test_without_youtube_key_reports_limitation(ctx, fakes):
    from dertevideos.providers import market as msrc
    from test_production import FakeWiki
    msrc.SOURCE_FACTORY = lambda db, creds: {"youtube": None, "wikimedia": FakeWiki()}
    uid, proj = _user_project(ctx)
    pid = orchestrator_create(ctx, uid, proj)
    _drain(ctx, approve=False)
    rep = overview(ctx, pid)["market"]["report"]
    assert not rep["sources"]["youtube"]["ok"] and "YOUTUBE_API_KEY" in rep["sources"]["youtube"]["error"]
    assert not rep["prediction"]["sufficient"] and rep["prediction"]["curves"] is None
    assert "competition" not in rep["components"]            # no invented competition data
    assert rep["uncertainty"]["level"] == "sin predicción"


# ---------------------------------------------------------------- follow-up + calibration

def test_publication_followup_records_outcome_and_schedules_next(ctx, fakes):
    from dertevideos.agents import market
    uid, proj = _user_project(ctx)
    pid = orchestrator_create(ctx, uid, proj)
    _drain(ctx, approve=False)
    market.approve(ctx, pid)
    market.link_video(ctx, pid, uid, "https://youtu.be/dQw4w9WgXcQ")
    # run only the follow-up job (production work for this test is irrelevant)
    ctx.db.execute("UPDATE productions SET status='paused' WHERE id=?", (pid,))
    for _ in range(30):
        if not process_one(ctx, "w"):
            break
    perf = market.performance(ctx, pid)
    assert perf["published"]["youtube_video_id"] == "dQw4w9WgXcQ"
    o = perf["outcomes"][-1]
    assert o["views"] == 1500 and o["horizon_days"] == 7 and o["source"] == "youtube_data_api"
    nxt = ctx.db.one("SELECT run_after FROM jobs WHERE type='intel_followup' AND status='queued'")
    assert nxt and nxt["run_after"] > now_iso()             # next horizon (15 days) scheduled in the future
    with pytest.raises(ValueError):
        market.link_video(ctx, pid, uid, "not a video")


def test_calibration_requires_enough_real_results(ctx):
    uid, proj = _user_project(ctx)
    def add(i, actual):
        pid = new_id("prd_")
        ctx.db.insert("productions", {"id": pid, "project_id": proj, "owner_id": uid, "command": "x", "status": "completed",
                                      "mode": "autonomous", "spec_json": "{}", "state_json": "{}", "budget_usd": 10, "blocker_json": None,
                                      "output_asset_id": None, "quality_json": "{}", "created_at": now_iso(), "updated_at": now_iso(),
                                      "finished_at": None})
        aid = new_id("mka_")
        ctx.db.insert("market_analyses", {"id": aid, "owner_id": uid, "production_id": pid, "round": 1, "idea": "x", "status": "done",
                                          "context_json": "{}", "data_json": "{}", "report_json": "{}", "score": 60, "recommendation": "r",
                                          "confidence": 0.5, "model_version": "t", "cost_usd": 0, "decision": "approved",
                                          "created_at": now_iso(), "finished_at": now_iso()})
        ctx.db.insert("predictions", {"id": new_id("pdn_"), "analysis_id": aid, "production_id": pid, "owner_id": uid, "horizon_days": 30,
                                      "pessimistic": 500, "intermediate": 1000, "optimistic": 2000, "calibration_factor": 1.0,
                                      "model_version": "t", "created_at": now_iso()})
        ctx.db.insert("video_outcomes", {"id": new_id("vo_"), "production_id": pid, "owner_id": uid, "youtube_video_id": "x" * 11,
                                         "horizon_days": 30, "age_days": 30, "views": actual, "likes": 0, "comments": 0,
                                         "analytics_json": "{}", "source": "youtube_data_api", "fetched_at": now_iso()})
    for i in range(4):
        add(i, 2000)
    r = calib.report(ctx.db, uid)
    assert r["factors"] == {} and "sin calibración" in r["status"] and r["horizons"][30]["n"] == 4
    add(4, 2000)
    r = calib.report(ctx.db, uid)
    assert r["factors"] == {30: 2.0} and r["horizons"][30]["coverage"] == 1.0


# ---------------------------------------------------------------- API

def test_intel_api_settings_and_decisions(ctx, fakes):
    from starlette.testclient import TestClient
    from dertevideos.api.app import create_app
    c = TestClient(create_app(ctx))
    h = {"X-DV-CSRF": "1"}
    c.post("/api/auth/register", json={"email": "i@x.es", "password": "supersecret123"}, headers=h)
    r = c.get("/api/intel/settings")
    assert r.status_code == 200 and r.json()["channel_mode"] == "nuevo" and abs(sum(r.json()["weights"].values()) - 1) < 1e-6
    assert c.put("/api/intel/settings", json={"channel_id": "bad"}, headers=h).status_code == 400
    r = c.put("/api/intel/settings", json={"channel_mode": "consolidado", "subscribers": 12000, "monetized": True}, headers=h)
    assert r.json()["subscribers"] == 12000 and r.json()["monetized"]
    pr = c.post("/api/productions", json={"command": "Documental de 2 minutos sobre la caída de Roma", "budget_usd": 40,
                                          "overrides": {"duration_s": 120}}, headers=h).json()
    pid = pr["production"]["id"]
    _drain(ctx, approve=False)
    o = c.get(f"/api/productions/{pid}").json()
    assert o["market"]["status"] == "awaiting" and o["market"]["report"]["channel"]["mode"] == "consolidado"
    assert c.post(f"/api/productions/{pid}/market/approve", json={"title": "Roma"}, headers=h).json()["market"]["status"] == "approved"
    assert c.post(f"/api/productions/{pid}/market/approve", json={}, headers=h).status_code == 409
    hist = c.get("/api/intel/analyses").json()
    assert hist[0]["decision"] == "approved" and hist[0]["score"] is not None
    assert c.get("/api/intel/calibration").json()["status"].startswith("sin calibración")
    assert c.get("/api/youtube/connect", follow_redirects=False).status_code == 400   # OAuth client not configured


# ---------------------------------------------------------------- helpers

def orchestrator_create(ctx, uid, proj):
    from dertevideos.agents import orchestrator
    return orchestrator.create_production(ctx, uid, proj, "Documental de 2 minutos sobre la caída del Imperio romano",
                                          budget_usd=40, overrides={"duration_s": 120})


def overview(ctx, pid):
    from dertevideos.agents import orchestrator
    return orchestrator.overview(ctx, pid)
