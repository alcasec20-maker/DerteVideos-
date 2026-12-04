from starlette.testclient import TestClient

from dertevideos.api.app import create_app
from dertevideos.jobs.worker import process_one

H = {"X-DV-CSRF": "1"}


def drain(ctx, limit=50):
    n = 0
    while process_one(ctx, "test-worker") and n < limit:
        n += 1
    return n


def _client(ctx):
    return TestClient(create_app(ctx))


def _register(c, email="ana@example.com"):
    r = c.post("/api/auth/register", json={"email": email, "password": "contraseña-segura-1"}, headers=H)
    assert r.status_code == 201, r.text
    return r.json()


def test_auth_and_isolation(ctx):
    c = _client(ctx)
    assert c.get("/api/projects").status_code == 401
    _register(c)
    pid = c.post("/api/projects", json={"name": "Demo"}, headers=H).json()["id"]
    # CSRF header required for cookie-authenticated mutations
    assert c.post("/api/projects", json={"name": "x"}).status_code == 403
    other = _client(ctx)
    _register(other, "eve@example.com")
    assert other.get(f"/api/projects/{pid}").status_code == 404
    assert other.get(f"/api/projects/{pid}/timeline").status_code == 404
    c.post("/api/auth/logout", headers=H)
    assert c.post("/api/auth/login", json={"email": "ana@example.com", "password": "mal"}, headers=H).status_code == 401
    assert c.post("/api/auth/login", json={"email": "ana@example.com", "password": "contraseña-segura-1"},
                  headers=H).status_code == 200


def test_security_headers(ctx):
    r = _client(ctx).get("/")
    assert r.status_code == 200 and "default-src 'self'" in r.headers["content-security-policy"]


def test_full_pipeline(ctx, media):
    c = _client(ctx)
    _register(c)
    pid = c.post("/api/projects", json={"name": "Pipeline", "budget_usd": 2}, headers=H).json()["id"]
    for key in ("talk", "broll", "image", "music"):
        f = media[key]
        r = c.put(f"/api/projects/{pid}/assets?filename={f.name}", content=f.read_bytes(), headers=H)
        assert r.status_code == 201, r.text
    assert drain(ctx) == 4
    assets = {a["filename"]: a for a in c.get(f"/api/projects/{pid}/assets").json()}
    assert assets["talk.mp4"]["kind"] == "video" and assets["talk.mp4"]["quality_class"] == "720p"
    assert assets["talk.mp4"]["has_proxy"] and assets["talk.mp4"]["analysis"]["speech_segments"]
    assert assets["photo.png"]["kind"] == "image" and assets["music_bed.wav"]["kind"] == "audio"
    assert c.get(f"/api/assets/{assets['talk.mp4']['id']}/thumb").status_code == 200
    lic = c.get(f"/api/projects/{pid}/licenses").json()
    assert len(lic) == 4 and all(l["provider"] == "user_upload" for l in lic)

    # natural-language production command -> blueprint (rules planner, no API key in tests)
    r = c.post(f"/api/projects/{pid}/command", headers=H, json={
        "command": "Crea un TikTok de 8 segundos con música. guion: Esto es DerteVideos. Una instrucción entra y un vídeo sale."})
    assert r.status_code == 201, r.text
    bp = r.json()
    assert bp["planner"] == "rules" and bp["blueprint"]["executable"]
    assert bp["blueprint"]["sections"]["music"]["status"] == "ready"
    r = c.post(f"/api/projects/{pid}/blueprints/{bp['blueprint_id']}/approve", headers=H)
    assert r.status_code == 200, r.text
    drain(ctx)
    jobs = c.get(f"/api/jobs?project_id={pid}").json()
    assert all(j["status"] == "succeeded" for j in jobs), [(j["type"], j["error"]) for j in jobs]
    renders = c.get(f"/api/projects/{pid}/renders").json()
    assert len(renders) == 1
    rd = renders[0]
    assert rd["qc_report"]["measured"]["width"] == 1080 and rd["qc_report"]["measured"]["height"] == 1920
    assert rd["quality_report"]["native"] is False   # 720p/800x600 sources -> honest label
    assert "NO es" in rd["quality_report"]["label"]
    out = c.get(f"/api/assets/{rd['output_asset_id']}/file")
    assert out.status_code == 200 and len(out.content) > 10_000

    tl = c.get(f"/api/projects/{pid}/timeline").json()
    assert abs(tl["duration"] - 8) < 0.05 and tl["timeline"]["cues"]
    assert any(t["role"] == "music" for t in tl["timeline"]["tracks"])

    # natural-language timeline edit
    r = c.post(f"/api/projects/{pid}/command", headers=H, json={"command": "Quita los primeros 2 segundos"})
    assert r.status_code == 200 and r.json()["type"] == "edit"
    tl2 = c.get(f"/api/projects/{pid}/timeline").json()
    assert abs(tl2["duration"] - 6) < 0.05 and tl2["version"] == tl["version"] + 1

    # manual op with optimistic concurrency
    first = tl2["timeline"]["tracks"][0]["clips"][0]["id"]
    assert c.post(f"/api/projects/{pid}/timeline/ops", headers=H,
                  json={"op": "move", "clip_id": first, "index": 5, "base_version": tl["version"]}).status_code == 409
    assert c.post(f"/api/projects/{pid}/timeline/ops", headers=H,
                  json={"op": "move", "clip_id": first, "index": 5, "base_version": tl2["version"]}).status_code == 200

    # explicit render in 16:9, then notifications and costs
    r = c.post(f"/api/projects/{pid}/render", headers=H, json={"aspect": "16:9", "resolution": "720p"})
    assert r.status_code == 202
    drain(ctx)
    assert len(c.get(f"/api/projects/{pid}/renders").json()) == 2
    notes = c.get("/api/notifications").json()
    assert sum(1 for n in notes if n["kind"] == "render_done") == 2
    costs = c.get(f"/api/projects/{pid}/costs").json()
    assert costs["spent_usd"] > 0

    # cannot delete an asset used by the timeline
    used = tl2["timeline"]["tracks"][0]["clips"][0]["asset_id"]
    assert c.delete(f"/api/assets/{used}", headers=H).status_code == 409


def test_budget_guard_blocks_render(ctx, media):
    c = _client(ctx)
    _register(c)
    pid = c.post("/api/projects", json={"name": "Barato", "budget_usd": 0}, headers=H).json()["id"]
    c.put(f"/api/projects/{pid}/assets?filename=broll.mp4", content=media["broll"].read_bytes(), headers=H)
    drain(ctx)
    aid = c.get(f"/api/projects/{pid}/assets").json()[0]["id"]
    assert c.post(f"/api/projects/{pid}/timeline/ops", headers=H, json={"op": "add", "asset_id": aid}).status_code == 200
    r = c.post(f"/api/projects/{pid}/render", headers=H, json={"resolution": "4k"})
    assert r.status_code == 402


def test_failed_job_reports_error(ctx):
    c = _client(ctx)
    _register(c)
    pid = c.post("/api/projects", json={"name": "Roto"}, headers=H).json()["id"]
    c.put(f"/api/projects/{pid}/assets?filename=notes.txt", content=b"esto no es un video", headers=H)
    drain(ctx)
    job = c.get(f"/api/jobs?project_id={pid}").json()[0]
    assert job["status"] == "failed" and "no reconocido" in job["error"]
    assert any(n["kind"] == "job_failed" for n in c.get("/api/notifications").json())
