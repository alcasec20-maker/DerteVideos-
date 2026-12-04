from dertevideos import budget
from dertevideos.agents import orchestrator
from dertevideos.providers.check import redact
from dertevideos.providers.llm import strictify

from test_production import _drain, _user_project, fakes  # noqa: F401  (fixture re-export)


def test_budget_reservations_respect_all_limits(ctx):
    uid, pid = _user_project(ctx)
    prod = orchestrator.create_production(ctx, uid, pid, "Documental de 30 segundos sobre Roma", budget_usd=10)
    budget.save_settings(ctx, uid, {"monthly_eur": 150, "per_production_eur": 35, "provider_caps_eur": {"runway": 1.0}})
    kw = dict(owner_id=uid, production_id=prod, agent="generator", production_budget=10, agent_cap=10)
    r1, _ = budget.reserve(ctx, provider="runway", amount=0.6, **kw)
    assert r1
    r2, why = budget.reserve(ctx, provider="runway", amount=0.6, **kw)          # concurrent call would exceed runway cap
    assert r2 is None and "runway" in why
    budget.release(ctx, r1)
    r3, _ = budget.reserve(ctx, provider="runway", amount=0.6, **kw)
    assert r3
    r4, why = budget.reserve(ctx, provider="openai_image", amount=9.9, **kw)    # production budget incl. reservation
    assert r4 is None and "producción" in why
    budget.save_settings(ctx, uid, {"monthly_eur": 1, "per_production_eur": 1, "provider_caps_eur": {"runway": 1}})
    r5, why = budget.reserve(ctx, provider="elevenlabs", amount=0.6, **kw)      # monthly 1 € ≈ 1.08 USD, 0.6 reserved
    assert r5 is None and "mensual" in why


def test_budget_settings_validation(ctx):
    uid, _ = _user_project(ctx)
    s = budget.save_settings(ctx, uid, {"monthly_eur": 150, "per_production_eur": 35})
    assert s["per_production_eur"] == 35 and s["provider_caps_eur"]["runway"] == 12.0
    import pytest
    with pytest.raises(ValueError):
        budget.save_settings(ctx, uid, {"monthly_eur": 10, "per_production_eur": 35})


def test_regenerate_single_scene_uses_cache_elsewhere(ctx, fakes):  # noqa: F811
    uid, pid = _user_project(ctx)
    prod = orchestrator.create_production(ctx, uid, pid, "Documental de 30 segundos sobre Roma", budget_usd=5,
                                          overrides={"resolution": "720p"})
    _drain(ctx)
    assert orchestrator.overview(ctx, prod)["production"]["status"] == "completed"
    tts_before = ctx.db.one("SELECT COUNT(*) n FROM cost_entries WHERE production_id=? AND category='tts'", (prod,))["n"]
    orchestrator.regenerate_scene(ctx, prod, 2, "narration")
    _drain(ctx)
    ov = orchestrator.overview(ctx, prod)
    assert ov["production"]["status"] == "completed"
    tts_after = ctx.db.one("SELECT COUNT(*) n FROM cost_entries WHERE production_id=? AND category='tts'", (prod,))["n"]
    assert tts_after == tts_before + 1                       # only scene 2 was re-synthesised
    assert ctx.db.one("SELECT COUNT(*) n FROM production_tasks WHERE production_id=? AND key='scene:1:render' AND attempts=1",
                      (prod,))["n"] == 1                    # other scenes untouched
    # identical narration in a new production is served from the cache (no new TTS charge)
    prod2 = orchestrator.create_production(ctx, uid, pid, "Documental de 30 segundos sobre Roma", budget_usd=5,
                                           overrides={"resolution": "720p"})
    _drain(ctx)
    assert ctx.db.one("SELECT COUNT(*) n FROM cost_entries WHERE production_id=? AND category='tts'", (prod2,))["n"] == 0
    assert ctx.db.one("SELECT SUM(hits) h FROM narration_cache")["h"] >= 3


def test_strict_schema_and_redaction():
    s = strictify({"type": "object", "properties": {"a": {"type": "string", "maxLength": 3},
                                                    "b": {"type": "object", "properties": {"c": {"type": "number", "minimum": 0}}, "required": []}},
                   "required": ["a"]})
    assert s["required"] == ["a", "b"] and s["additionalProperties"] is False
    assert s["properties"]["b"]["required"] == ["c"] and "minimum" not in s["properties"]["b"]["properties"]["c"]
    assert "maxLength" not in s["properties"]["a"]
    assert "12345678" not in redact("GET /api/?key=12345678-0000aaaa1111bbbb2222cccc&q=1")
