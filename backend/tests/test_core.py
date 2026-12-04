import time

import pytest

from dertevideos.jobs.queue import JobCancelled
from dertevideos.planner.blueprint import build_blueprint
from dertevideos.planner.costs import BudgetExceeded, estimate_production, guard
from dertevideos.planner.interpret import parse_edit, parse_request
from dertevideos.security import SecretBox, decode_token, hash_password, issue_token, verify_password
from dertevideos.timeline import (Clip, Cue, EditError, Timeline, Track, fit_to_duration, move_clip, split_clip,
                                  trim_timeline_start)


# ---------------- security
def test_password_hash_roundtrip():
    h = hash_password("una-contraseña-larga")
    assert h.startswith("scrypt$") and verify_password("una-contraseña-larga", h)
    assert not verify_password("otra", h)
    with pytest.raises(ValueError):
        hash_password("corta")


def test_tokens_and_secretbox():
    t = issue_token("k" * 40, "usr_1", 60)
    assert decode_token("k" * 40, t) == "usr_1"
    assert decode_token("x" * 40, t) is None
    box = SecretBox("", "dev-secret")
    c = box.encrypt("oauth-refresh-token")
    assert c != "oauth-refresh-token" and box.decrypt(c) == "oauth-refresh-token"


# ---------------- timeline
def _tl():
    tl = Timeline()
    tl.main.clips = [Clip(id="a", asset_id="x", in_s=0, out_s=4), Clip(id="b", asset_id="y", in_s=1, out_s=3),
                     Clip(id="c", asset_id="z", in_s=0, out_s=2)]
    tl.tracks.append(Track(id="A1", kind="audio", role="music", clips=[Clip(asset_id="m", start=0, in_s=0, out_s=8)]))
    tl.cues = [Cue(start=0, end=2, text="uno"), Cue(start=5, end=7, text="dos")]
    return tl


def test_layout_and_duration():
    tl = _tl()
    assert tl.duration == 8.0
    assert [s for s, _ in tl.main_layout()] == [0, 4, 6]


def test_move_split_trim_start():
    tl = move_clip(_tl(), "V1", "b", 0)
    assert [c.id for c in tl.main.clips] == ["b", "a", "c"]
    tl2 = split_clip(_tl(), "V1", "a", 1.5)
    assert len(tl2.main.clips) == 4 and tl2.main.clips[0].out_s == 1.5 and tl2.main.clips[1].in_s == 1.5
    tl3 = trim_timeline_start(_tl(), 5)
    assert tl3.duration == 3.0 and tl3.main.clips[0].id == "b" and tl3.main.clips[0].in_s == 2.0
    assert tl3.track("A1").clips[0].in_s == 5 and tl3.cues[0].text == "dos" and tl3.cues[0].start == 0


def test_fit_to_duration_and_locked():
    tl = fit_to_duration(_tl(), 6)
    assert abs(tl.duration - 6) < 0.01
    locked = _tl()
    locked.main.locked = True
    with pytest.raises(EditError):
        move_clip(locked, "V1", "a", 2)


# ---------------- interpretation
def test_parse_spanish_master_example():
    r = parse_request("Crea un TikTok de 60 segundos explicando los lugares abandonados más peligrosos del mundo. "
                      "Usa metraje cinematográfico de Envato, narración en español, subtítulos dinámicos, música dramática, "
                      "4K y publícalo en mi TikTok y YouTube Shorts.")
    assert r.duration_s == 60 and r.platforms == ["youtube_shorts", "tiktok"] or set(r.platforms) == {"tiktok", "youtube_shorts"}
    assert r.aspect == "9:16" and r.resolution == "4k" and r.language == "es-ES"
    assert r.narration and r.music and "envato" in r.stock_sources and r.publish_requested
    assert "dramatic" in r.mood and "lugares abandonados" in r.topic


def test_parse_english_and_minutes():
    r = parse_request("Create a 10-minute YouTube documentary about artificial intelligence in English")
    assert r.duration_s == 600 and r.platforms == ["youtube"] and r.aspect == "16:9" and r.language == "en-US"


def test_parse_edit_intents():
    assert parse_edit("Quita los primeros 3 segundos").to_dict() == {"op": "trim_start", "params": {"seconds": 3}}
    assert parse_edit("Make the video 10 seconds shorter").op == "shorten_by"
    assert parse_edit("Mueve la segunda escena antes de la introducción").params == {"from": 2, "to": 1}
    assert parse_edit("move the last scene to the start").params == {"from": -1, "to": 1}
    assert parse_edit("quita los subtítulos").params == {"enabled": False}
    assert parse_edit("Crea un vídeo sobre Roma") is None


def test_blueprint_statuses_are_honest():
    req = parse_request("Crea un TikTok de 30 segundos sobre Roma con narración y publícalo mañana a las 19:00").to_dict()
    bp = build_blueprint(req, [], None)
    s = bp["sections"]
    assert s["script"]["status"] == "needs_llm"
    assert s["stock_searches"]["status"].startswith("planned")
    assert bp["publish"]["status"] == "planned:5" and not bp["executable"]
    assert set(bp["order"]) == set(s)
    bp2 = build_blueprint(parse_request("Vídeo de 20 segundos. guion: Roma no se construyó en un día.").to_dict(),
                          [{"id": "a1", "kind": "video", "filename": "x.mp4", "duration_s": 10}], None)
    assert bp2["sections"]["script"]["status"] == "ready" and bp2["executable"]


def test_costs_and_guard():
    est = estimate_production({"duration_s": 60, "resolution": "4k", "fps": 30, "platforms": ["tiktok", "youtube"]},
                              uses_llm=True)
    assert est["total"] > 0 and "llm" in est["lines"]
    with pytest.raises(BudgetExceeded):
        guard(2.0, budget=1.0)
    guard(0.5, budget=1.0, spent=0.4)


# ---------------- queue
def test_queue_priority_retry_cancel(ctx):
    q = ctx.queue
    low = q.enqueue("t", {}, priority=0)
    high = q.enqueue("t", {}, priority=10)
    j = q.claim("w1")
    assert j["id"] == high and j["status"] == "running" and j["attempts"] == 1
    assert q.fail(high, "boom") == "queued"           # retry scheduled with backoff
    assert q.claim("w1")["id"] == low                  # high is not runnable yet (run_after in future)
    q.succeed(low, {"ok": 1})
    assert q.get(low)["status"] == "succeeded"
    ctx.db.execute("UPDATE jobs SET run_after='2000-01-01' WHERE id=?", (high,))
    j = q.claim("w2")
    assert j["id"] == high and j["attempts"] == 2
    q.cancel(high)
    with pytest.raises(JobCancelled):
        q.heartbeat(high, 0.5)


def test_queue_reclaims_stale_lease(ctx):
    q = ctx.queue
    jid = q.enqueue("t", {})
    q.claim("dead-worker")
    ctx.db.execute("UPDATE jobs SET locked_at='2000-01-01T00:00:00+00:00' WHERE id=?", (jid,))
    j = q.claim("alive")
    assert j["id"] == jid and j["locked_by"] == "alive" and j["attempts"] == 2


def test_queue_exhausts_attempts(ctx):
    q = ctx.queue
    jid = q.enqueue("t", {}, max_attempts=1)
    q.claim("w")
    assert q.fail(jid, "x") == "failed" and q.get(jid)["status"] == "failed"
