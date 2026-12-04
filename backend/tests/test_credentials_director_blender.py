"""Credential resolution/persistence, provider check classification, safe resume, the Anthropic Managed
Agent director (offline double of the real API shapes) and the Blender engine (real render when the
`blender` binary is installed — CI installs it)."""
import json
import os
import shutil
from pathlib import Path

import pytest

from dertevideos.db import now_iso
from test_production import _drain, _user_project, fakes  # noqa: F401


# ---------------------------------------------------------------- credentials

def test_shared_persistent_keys_survive_restart_and_processes(tmp_path, monkeypatch):
    monkeypatch.setenv("DV_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("DV_SECRET_KEY", raising=False)
    monkeypatch.delenv("DV_ENCRYPTION_KEY", raising=False)
    monkeypatch.setenv("DV_ENV", "production")
    from dertevideos.credentials import Credentials
    from dertevideos.services import build_context
    api = build_context()                      # "API process"
    uid, _ = _user_project(api)
    Credentials(api.db, api.secrets, uid).set("openai", "  sk-test-123456789\r\n")
    worker = build_context()                   # "worker process" / restarted container: same volume
    assert worker.secrets.fingerprint == api.secrets.fingerprint
    c = Credentials(worker.db, worker.secrets, uid)
    assert c.get("openai") == "sk-test-123456789" and c.source("openai") == "guardada (cifrada)"
    assert (tmp_path / "data" / "keys" / "encryption.key").stat().st_mode & 0o777 == 0o600


def test_legacy_key_still_decrypts_and_is_rotated(tmp_path, monkeypatch):
    monkeypatch.setenv("DV_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("DV_SECRET_KEY", "legacy-secret-0123456789abcdefghijklmnop")
    monkeypatch.delenv("DV_ENCRYPTION_KEY", raising=False)
    from dertevideos.credentials import Credentials
    from dertevideos.security import SecretBox
    from dertevideos.services import build_context
    ctx = build_context()
    uid, _ = _user_project(ctx)
    old = SecretBox("", "legacy-secret-0123456789abcdefghijklmnop")       # how older builds encrypted
    ctx.db.insert("provider_credentials", {"id": "pc1", "user_id": uid, "provider": "anthropic", "scopes": "",
                                           "token_ciphertext": old.encrypt("sk-ant-legacy-0001"), "expires_at": None,
                                           "status": "connected", "created_at": now_iso(), "updated_at": now_iso()})
    c = Credentials(ctx.db, ctx.secrets, uid)
    assert c.get("anthropic") == "sk-ant-legacy-0001"
    ct = ctx.db.one("SELECT token_ciphertext FROM provider_credentials WHERE id='pc1'")["token_ciphertext"]
    assert ctx.secrets.is_primary(ct)          # transparently re-encrypted with the current key


def test_unreadable_key_reported_and_env_aliases(ctx, monkeypatch):
    from dertevideos.credentials import Credentials
    uid, _ = _user_project(ctx)
    ctx.db.insert("provider_credentials", {"id": "pc2", "user_id": uid, "provider": "openai", "scopes": "",
                                           "token_ciphertext": "gAAAAAgarbage", "expires_at": None, "status": "connected",
                                           "created_at": now_iso(), "updated_at": now_iso()})
    monkeypatch.setenv("CLAUDE_API_KEY", '"sk-ant-from-alias-99"')
    c = Credentials(ctx.db, ctx.secrets, uid)
    inf = c.info("openai")
    assert inf["stored_unreadable"] and not inf["configured"]
    assert c.get("anthropic") == "sk-ant-from-alias-99" and c.info("anthropic")["env_var"] == "CLAUDE_API_KEY"
    with pytest.raises(ValueError):
        c.set("openai", "   ")                 # never overwrite an existing key with blanks
    from dertevideos.agents import orchestrator
    blockers, _ = orchestrator.preflight(ctx, uid, stage="production")
    assert any("no se puede descifrar" in b["message"] for b in blockers)


def test_check_classification():
    from dertevideos.providers.check import classify
    assert classify(401, "invalid x-api-key") == "invalid_key"
    assert classify(400, "Your credit balance is too low to access the Anthropic API") == "insufficient_credit"
    assert classify(429, '{"error":{"code":"insufficient_quota"}}') == "insufficient_credit"
    assert classify(429, "rate limit") == "rate_limited"
    assert classify(500, "boom") == "error"


def test_market_stage_does_not_require_narration(ctx, monkeypatch):
    from dertevideos.agents import orchestrator, runtime
    from dertevideos.agents.runtime import Providers
    from test_production import FakeLLM
    runtime.PROVIDER_FACTORY = lambda creds: Providers(llm=FakeLLM(), tts={}, aligner=None, sources=[], generators={})
    try:
        uid, _ = _user_project(ctx)
        b_market, _ = orchestrator.preflight(ctx, uid, stage="market")
        b_prod, _ = orchestrator.preflight(ctx, uid, stage="production")
        assert b_market == [] and any(b["provider"] == "elevenlabs" for b in b_prod)
    finally:
        runtime.PROVIDER_FACTORY = None


def test_provider_api_status_and_single_check(ctx, monkeypatch):
    from starlette.testclient import TestClient
    from dertevideos.api.app import create_app
    from dertevideos.providers import check
    calls = []
    monkeypatch.setitem(check.CHECKS, "openai", lambda k: calls.append(k) or {"ok": False, "status": "insufficient_credit", "http": 429,
                                                                             "error": "insufficient_quota"})
    c = TestClient(create_app(ctx))
    h = {"X-DV-CSRF": "1"}
    c.post("/api/auth/register", json={"email": "p@x.es", "password": "supersecret123"}, headers=h)
    r = c.put("/api/providers/openai", json={"secret": "sk-live-abcdefghijkl"}, headers=h).json()
    assert r["check"]["status"] == "insufficient_credit" and calls == ["sk-live-abcdefghijkl"]
    p = next(x for x in r["providers"] if x["id"] == "openai")
    assert p["configured"] and p["hint"] == "…ijkl" and p["check"]["status"] == "insufficient_credit"
    assert "sk-live" not in json.dumps(r)
    assert c.put("/api/providers/openai", json={"secret": ""}, headers=h).status_code == 400
    assert next(x for x in c.get("/api/providers").json()["providers"] if x["id"] == "openai")["configured"]
    assert c.post("/api/providers/anthropic/check", headers=h).json()["results"]["anthropic"]["status"] in ("not_configured", "ok", "invalid_key", "connection_error", "insufficient_credit", "error")
    d = c.get("/api/system/diagnostics").json()
    assert d["processes"] and d["processes"][0]["key_fingerprint"] == ctx.secrets.fingerprint
    assert "sk-" not in json.dumps(d)


def test_resume_does_not_duplicate_live_jobs(ctx, fakes):
    from dertevideos.agents import orchestrator
    uid, proj = _user_project(ctx)
    pid = orchestrator.create_production(ctx, uid, proj, "Documental de 2 minutos sobre Roma", budget_usd=40, overrides={"duration_s": 120})
    t = ctx.db.one("SELECT id, job_id FROM production_tasks WHERE production_id=? AND key='market_intelligence'", (pid,))
    ctx.db.execute("UPDATE productions SET status='needs_input', blocker_json='[{\"kind\":\"x\",\"message\":\"m\"}]' WHERE id=?", (pid,))
    orchestrator.resume(ctx, pid)
    jobs = ctx.db.all("SELECT id FROM jobs WHERE type='agent_task' AND json_extract(payload_json,'$.task_id')=?", (t["id"],))
    assert len(jobs) == 1                     # still-queued job kept, not duplicated


# ---------------------------------------------------------------- director (Managed Agents)

class FakeAgents:
    """Offline double reproducing the event shapes observed on the live API."""
    def __init__(self, key):
        self.sent, self.created = [], []
        self.ev = []
        self.cost = 0

    def get_agent(self, aid):
        return {"id": aid, "name": "DerteVideos Production Director", "model": {"id": "claude-opus-5-5"}, "version": 1,
                "tools": [{"type": "agent_toolset_20260401"}], "archived_at": None}

    def list_environments(self):
        return [{"id": "env_existing", "name": "dertevideos-production-env"}]

    def create_session(self, **kw):
        self.created.append(kw)
        return {"id": "sesn_1", "status": "idle", "agent": {"version": 1}}

    def message(self, sid, text):
        self.sent.append(("msg", text))
        self.ev += [{"id": "e1", "type": "user.message"},
                    {"id": "e2", "type": "agent.custom_tool_use", "name": "dv_production_status", "input": {}},
                    {"id": "e3", "type": "agent.custom_tool_use", "name": "dv_note", "input": {"kind": "report", "message": "Todo en orden"}}]

    def tool_result(self, sid, tid, text, is_error=False):
        self.sent.append(("tool", tid, json.loads(text), is_error))
        if len([s for s in self.sent if s[0] == "tool"]) == 2:
            self.cost = 7
            self.ev += [{"id": "e4", "type": "agent.message", "content": [{"type": "text", "text": "Revisión hecha."}]},
                        {"id": "e5", "type": "session.status_idle", "stop_reason": {"type": "end_turn"}}]

    def events(self, sid):
        return list(self.ev)

    def get_session(self, sid):
        return {"id": sid, "status": "idle", "usage": {"list_cost": {"amount": str(self.cost), "currency": "USD"}, "input_tokens": 10, "output_tokens": 5}}


def test_director_turn_tools_cost_and_gates(ctx, fakes, monkeypatch):
    from dertevideos.agents import director_agent, orchestrator
    from dertevideos.credentials import Credentials
    from dertevideos.jobs.worker import process_one
    from dertevideos.providers import managed_agents as ma
    fake = FakeAgents("k")
    ma.CLIENT_FACTORY = lambda key: fake
    try:
        uid, proj = _user_project(ctx)
        Credentials(ctx.db, ctx.secrets, uid).set("anthropic", "sk-ant-test-000000")
        director_agent.save_settings(ctx, uid, {"agent_id": "agent_01WgVo35Vb6nUP6EFJSP4NQ9"})
        with pytest.raises(ValueError):
            director_agent.save_settings(ctx, uid, {"agent_id": "nope"})
        pid = orchestrator.create_production(ctx, uid, proj, "Documental de 2 minutos sobre Roma", budget_usd=40, overrides={"duration_s": 120})
        assert director_agent.maybe_turn(ctx, pid, "usuario", "Revisa el estado")
        for _ in range(20):
            job = ctx.db.one("SELECT id FROM jobs WHERE type='director_turn' AND status='queued'")
            if not job:
                break
            process_one(ctx, "w")
        kw = fake.created[0]
        assert kw["environment_id"] == "env_existing" and {t["name"] for t in kw["extra_tools"]} >= {"dv_production_status", "dv_render_3d", "dv_note"}
        assert not any(t["name"] in ("dv_approve", "approve") for t in kw["extra_tools"])        # no approval powers
        tools = [s for s in fake.sent if s[0] == "tool"]
        assert tools[0][2]["production"]["status"] in ("running", "planning", "needs_input") and tools[1][2] == {"ok": True}
        assert "[DerteVideos · contexto" in fake.sent[0][1]
        tr = director_agent.transcript(ctx, pid)
        assert tr["session"]["session_id"] == "sesn_1" and any(m["summary"] == "Revisión hecha." for m in tr["messages"])
        cost = ctx.db.one("SELECT SUM(amount_usd) s FROM cost_entries WHERE production_id=? AND agent='director_agent'", (pid,))["s"]
        assert cost == pytest.approx(0.07)
        notes = json.loads(ctx.db.one("SELECT state_json FROM productions WHERE id=?", (pid,))["state_json"])["notes"]
        assert any("Todo en orden" in n["message"] for n in notes)
    finally:
        ma.CLIENT_FACTORY = None


def test_director_not_configured_is_silent(ctx):
    from dertevideos.agents import director_agent
    uid, proj = _user_project(ctx)
    os.environ.pop("ANTHROPIC_AGENT_ID", None)
    assert director_agent.get_settings(ctx, uid)["agent_id"] == ""
    assert director_agent.verify(ctx, uid)["status"] == "not_configured"


# ---------------------------------------------------------------- Blender

def test_blender_spec_whitelists_and_clamps():
    from dertevideos.media.blender import spec
    raw = {"objects": [{"id": "a;rm -rf", "kind": "primitive", "shape": "evil", "location": [1e9, "x", 2], "material": {"color": "red"}},
                       {"id": "m", "kind": "model", "model_asset": "../../etc/passwd"},
                       {"id": "t", "kind": "preset", "preset": "temple", "keys": [{"t": 99, "location": [0, 0, 1]}]},
                       {"id": "x", "kind": "python", "code": "import os"}],
           "camera": {"keys": []}, "lights": [{"type": "LASER"}]}
    j = spec.normalise(raw, duration_s=4, fps=24, resolution=(320, 180), resolve_model=lambda i: None, resolve_texture=lambda i: None)
    assert [o["kind"] for o in j["objects"]] == ["primitive", "preset"]
    o = j["objects"][0]
    assert o["shape"] == "cube" and o["location"] == [500, 0, 2] and o["material"]["color"] == "#9a8f80" and o["id"] == "a_rm_-rf"
    assert j["objects"][1]["keys"][0]["t"] == 4 and j["camera"]["keys"] and j["lights"][0]["type"] == "SUN"
    with pytest.raises(spec.SpecError):
        spec.normalise({"objects": []}, duration_s=2, fps=24, resolution=(64, 36), resolve_model=lambda i: None, resolve_texture=lambda i: None)


def test_blender_clean_env_has_no_secrets(monkeypatch):
    from dertevideos.media.blender import engine
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-secret")
    monkeypatch.setenv("DV_ENCRYPTION_KEY", "x")
    env = engine._clean_env("/tmp/x")
    assert not any("KEY" in k or "SECRET" in k or k.startswith("DV_") for k in env)


@pytest.mark.skipif(not shutil.which(os.environ.get("DV_BLENDER_BIN") or "blender"), reason="Blender no instalado")
def test_blender_real_render_short_clip(tmp_path):
    """Real headless render: sketch + 1 s animation (stylised temple, character walking, camera move) → MP4."""
    from dertevideos.media import probe
    from dertevideos.media.blender import engine, spec
    st = engine.selftest()
    assert st["ok"], st
    raw = {"world": {"color": "#c9a46a", "strength": 0.8},
           "objects": [{"id": "ground", "kind": "terrain", "size": [30, 30], "material": {"color": "#8a7350"}},
                       {"id": "temple", "kind": "preset", "preset": "temple", "location": [0, 4, 0], "material": {"color": "#e8dcc4"}},
                       {"id": "legionary", "kind": "character", "location": [-2, -1, 0], "character": {"accessory": "helmet", "pose": "walk"},
                        "keys": [{"t": 0, "location": [-2, -1, 0]}, {"t": 1, "location": [-1, -1, 0]}]},
                       {"id": "title", "kind": "text", "text": "ROMA", "location": [0, 0, 3]}],
           "camera": {"keys": [{"t": 0, "location": [7, -9, 3], "look_at": [0, 2, 1.5]}, {"t": 1, "location": [6, -8, 3.2], "look_at": [0, 2, 1.5]}]},
           "lights": [{"type": "SUN", "location": [5, -5, 10], "energy": 4}]}
    job = spec.normalise(raw, duration_s=1.0, fps=12, resolution=(320, 180), resolve_model=lambda i: None, resolve_texture=lambda i: None)
    job.update({"mode": "sketch", "render": {"samples": 4, "device": "CPU", "threads": 2, "bounces": 2}})
    info, work = engine.run_job(job, timeout=300)
    assert (work / "out" / "sketch.png").stat().st_size > 1000 and info["seconds_per_frame"] > 0
    shutil.rmtree(work)
    frames = []
    job.update({"mode": "render", "save_blend": True, "export_glb": True})
    info, work = engine.run_job(job, on_line=lambda line, w: frames.append(line) if line.startswith("DVFRAME") else None, timeout=600)
    try:
        assert info["frames"] == 12 and len(frames) == 12 and frames[-1] == "DVFRAME 12 12"
        assert (work / "out" / "scene.blend").is_file()
        out = engine.encode(work / "out" / "frames", tmp_path / "clip.mp4", fps=12, width=320, height=180)
        p = probe.probe(out, "ffprobe")
        assert (p.width, p.height) == (320, 180) and 0.9 <= p.duration_s <= 1.1
    finally:
        shutil.rmtree(work)


def test_blocked_market_is_not_shown_as_analysing_and_resume_continues(ctx, fakes):
    from dertevideos.agents import orchestrator
    from dertevideos.db import loads
    uid, proj = _user_project(ctx)
    pid = orchestrator.create_production(ctx, uid, proj, "Documental de 2 minutos sobre Roma", budget_usd=40, overrides={"duration_s": 120})
    st = loads(ctx.db.one("SELECT state_json FROM productions WHERE id=?", (pid,))["state_json"])
    st["market"] = {"status": "running", "round": 1}
    ctx.db.execute("UPDATE productions SET state_json=? WHERE id=?", (json.dumps(st), pid))
    orchestrator._block(ctx, pid, [{"kind": "credentials", "provider": "anthropic", "message": "Falta la clave de Claude"}])
    o = orchestrator.overview(ctx, pid)
    assert o["production"]["status"] == "needs_input" and o["market"]["status"] == "blocked"
    assert orchestrator.resume(ctx, pid) == []
    o = orchestrator.overview(ctx, pid)
    assert o["production"]["status"] == "running" and o["market"]["status"] == "queued"
    _drain(ctx, approve=False)
    assert orchestrator.overview(ctx, pid)["market"]["status"] == "awaiting"
    assert ctx.db.one("SELECT COUNT(*) n FROM market_analyses WHERE production_id=?", (pid,))["n"] == 1    # analysed once


def test_verify_cli_runs_offline(ctx, capsys):
    from dertevideos import verify
    _user_project(ctx)
    rc = verify.main(["--offline"])
    out = json.loads(capsys.readouterr().out)
    assert out["users"][0]["stages"]["market_analysis"].startswith("falta: anthropic")
    assert rc == 1 and "sk-" not in json.dumps(out)
