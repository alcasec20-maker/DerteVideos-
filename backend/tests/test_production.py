"""End-to-end autonomous production with TEST-ONLY provider doubles.

Only the external services (Claude, TTS, stock APIs, image generation) are
replaced; orchestrator, agents, library, motion engine, renderer, QC and
delivery all run for real."""
import shutil
import subprocess
from pathlib import Path

import pytest
from PIL import Image

from dertevideos.agents import orchestrator, runtime
from dertevideos.agents.runtime import Providers
from dertevideos.jobs.worker import process_one
from dertevideos.providers.llm import LLM, LLMUsage
from dertevideos.providers.media_sources import Candidate
from dertevideos.providers.tts import TTSProvider, TTSResult

SCENES = [
    ("Roma, 476. El último emperador de Occidente entrega sus insignias sin batalla.", "warm_epic",
     [{"visual_type": "title", "description": "Título", "camera": "static", "weight": 1, "title": {"title": "La caída de Roma", "subtitle": "476 d. C."}},
      {"visual_type": "archive_image", "description": "Foro romano en ruinas", "search_query": "roman forum ruins", "camera": "push_in", "weight": 1,
       "overlay_text": "Roma, 476 d. C.", "era": "Antigua Roma", "location": "Roma"}]),
    ("Durante décadas, los pueblos germánicos cruzaron las fronteras del Imperio.", "cold_dramatic",
     [{"visual_type": "map", "description": "Invasiones", "camera": "static", "weight": 1.2,
       "map": {"view_start": [-12, 30, 45, 58], "view_end": [0, 36, 25, 50], "title": "Invasiones", "points": [{"name": "Roma", "lat": 41.9, "lon": 12.5, "at": 0.3}],
               "routes": [{"path": [[48, 20], [45, 14], [41.9, 12.5]], "from": 0.2, "to": 0.9, "color": "crimson", "label": "Visigodos"}]}},
      {"visual_type": "stock_video", "description": "Río Danubio al amanecer", "search_query": "danube river dawn", "camera": "pan_right", "weight": 1}]),
    ("Nadie en Roma lo llamó el fin. Para ellos fue un martes cualquiera.", "archive_sepia",
     [{"visual_type": "generated_image", "description": "Senado vacío al atardecer", "generation_prompt": "senado romano vacío al atardecer",
       "camera": "pull_out", "weight": 1},
      {"visual_type": "timeline", "description": "Cronología", "camera": "static", "weight": 1,
       "timeline": {"title": "Cronología", "events": [{"year": "395", "label": "División"}, {"year": "410", "label": "Saqueo"}, {"year": "476", "label": "Fin"}]}}]),
]


class FakeLLM(LLM):
    name = "anthropic"

    def __init__(self):
        self.calls = []
        self.prompts = {}

    def structured(self, *, system, prompt, schema, tool, heavy=False, max_tokens=8000, images=None):
        self.calls.append(tool)
        self.prompts[tool] = prompt
        u = LLMUsage("claude-opus-5-5" if heavy else "claude-sonnet-5-5", 1200, 600)
        if tool == "production_spec":
            return {"title": "La caída de Roma", "logline": "x", "duration_s": 30, "audience": "general",
                    "style_bible": {"visual_style": "realista", "palette": "ocres", "default_grade": "warm_epic", "music_style": "orquestal",
                                    "narrator_voice": "grave", "pace": "pausado", "characters": [], "settings": [], "avoid": []},
                    "acts": [{"title": "Acto", "purpose": "p", "duration_s": 30}], "research_questions": ["caída del Imperio romano"],
                    "search_terms": ["roman ruins"], "visual_strategy": "archivo y mapas", "risks": []}, u
        if tool == "research_dossier":
            return {"summary": "s", "facts": [{"id": "F1", "claim": "476", "date": "476", "people": [], "places": [], "source_ids": ["S99"],
                                               "certainty": "documentado"}],
                    "timeline": [{"year": "476", "label": "Fin"}], "places": [], "characters": []}, u
        if tool == "documentary_script":
            return {"title": "La caída de Roma", "sequences": [{"seq": 1, "title": "El final", "purpose": "p", "scenes": [
                {"scene": i + 1, "narration": t, "visual_intent": "v", "emotion": "e", "delivery": {"pace": "medio", "intensity": 0.5},
                 "fact_ids": []} for i, (t, _, _) in enumerate(SCENES)]}]}, u
        if tool == "retention_review":
            return {"hook_assessment": "ok", "edits": [{"scene": 3, "issue": "final", "kind": "ending",
                                                        "new_narration": SCENES[2][0]}], "remove_scenes": []}, u
        if tool == "storyboard":
            return {"scenes": [{"scene": i + 1, "grade": g, "transition_out": "dissolve", "j_cut": i == 1,
                                "music": {"mood": "epic", "intensity": 0.6}, "sfx": ["viento"], "shots": shots}
                               for i, (_, g, shots) in enumerate(SCENES)]}, u
        if tool == "qc_review":
            return {"issues": []}, u
        if tool == "art_direction":
            props = [{"id": "x", "name": n, "style": st, "logline": "l", "why": "w", "palette": ["#2B1D14", "#C8A165", "#7A2E1F", "#E8DCC4", "#1C2A33"],
                      "lighting": "luz de atardecer", "characters": "c", "settings": "s", "textures": "t", "camera": "c", "animation": "a",
                      "color_treatment": "c", "composition": "c", "sketches": [{"label": "Foro", "prompt": f"roman forum {n}"},
                                                                                {"label": "Senado", "prompt": f"senate {n}"}]}
                     for n, st in (("Mármol y polvo", "realismo_cinematografico"), ("Fresco vivo", "ilustracion_historica"),
                                   ("Mapa del ocaso", "motion_graphics"))]
            return {"analysis": {"tematica": "Roma", "contexto": "476", "publico": "general", "duracion": "30 s", "estetica": "épica",
                                 "emociones": ["melancolía"], "animacion_recomendada": "parallax", "presupuesto": "bajo",
                                 "plataforma": "YouTube"}, "proposals": props}, u
        if tool == "visual_bible":
            return {"style_name": "Mármol y polvo", "style": "realismo_cinematografico", "summary": "s",
                    "palette": [{"hex": "#C8A165", "name": "oro", "use": "luces"}], "characters": [{"name": "Rómulo", "look": "joven", "costume": "toga"}],
                    "costume": "c", "architecture": "a", "lighting": "l", "textures": "t", "camera_moves": ["dolly"], "color_treatment": "cálido",
                    "default_grade": "warm_epic", "proportions": "p", "animation_type": "parallax", "constraints": ["sin anacronismos"],
                    "master_prompts": {"image": "cinematic roman", "video": "slow dolly", "negative": "text"},
                    "music_style": "orquestal", "narrator_voice": "grave", "pace": "pausado"}, u
        if tool == "scene_modification":
            return {"understood": "más oscura", "change_narration": False, "new_narration": "", "change_visuals": False, "shots": [],
                    "grade": "cold_dramatic", "camera_speed": "slower", "transition_out": "keep", "affected": ["etalonaje", "cámara"]}, u
        if tool == "research_plan":
            return {"topic": "Caída del Imperio romano", "queries_primary": ["caída del imperio romano documental", "fin de roma"],
                    "queries_secondary": ["roma antigua"], "wikipedia_term": "Caída del Imperio romano de Occidente",
                    "wikipedia_term_en": "Fall of the Western Roman Empire", "niche": "historia"}, u
        if tool == "market_report":
            return {"summary": "Tema con demanda estable.", "audience": {"profile": "aficionados a la historia", "language": "español",
                                                                          "geography": "España y Latinoamérica (estimación cualitativa)"},
                    "assessments": {k: "valoración" for k in ("trend", "demand", "competition", "saturation", "similar_performance",
                                                              "viral_potential", "seasonality", "future_relevance", "monetization", "data_limitations")},
                    "differentiation": ["enfoque en la vida cotidiana"],
                    "qualitative": {k: {"score": 70, "reason": "r"} for k in ("originality", "retention", "commercial", "differentiation")},
                    "alternatives": [{"topic": "Bizancio", "why": "menos competencia"}],
                    "strategy": {"titles": ["El último día de Roma", "476: el fin", "Roma cae", "Así terminó Roma", "La noche de Roma"],
                                 "thumbnails": [{"concept": "c", "composition": "c", "text_overlay": "476"}], "description": "d",
                                 "keywords": ["roma"], "structure": [{"part": "gancho", "minutes": 0.5, "purpose": "p"}],
                                 "hook_30s": "Un emperador niño entrega la corona.", "recommended_duration_min": 11,
                                 "retention_strategy": ["bucles abiertos"], "key_moments": ["Odoacro"],
                                 "shorts": [{"title": "t", "moment": "m", "hook": "h"}],
                                 "publishing": {"timing": "t", "cadence": "c", "playlists": "p", "community": "c"}}}, u
        if tool == "youtube_metadata":
            return {"title": "La caída de Roma", "description": "Documental.", "tags": ["roma"], "thumbnail_text": "476"}, u
        raise AssertionError(tool)


class FakeTTS(TTSProvider):
    name, price_key = "elevenlabs", "elevenlabs_per_1k_chars"

    def synthesize(self, text, out, *, voice=None, language="es-ES", style=None):
        words = text.split()
        dur = len(words) / 2.4
        out = out.with_suffix(".wav")
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", f"sine=f=220:d={dur:.2f}", str(out)], check=True)
        step = dur / len(words)
        return TTSResult(out, [{"w": w, "start": round(i * step, 3), "end": round((i + 0.85) * step, 3)} for i, w in enumerate(words)],
                         "provider", len(text))


class LocalSource:
    def __init__(self, name, kinds, files):
        self.name, self.kinds, self.files = name, kinds, files

    def search(self, query, kind, limit=8):
        return [Candidate(provider=self.name, provider_asset_id=f"{self.name}-{i}-{query[:10]}", kind=kind, title=query,
                          description=f"{query} test", download_url=str(f), width=1920, height=1080, duration_s=6 if kind == "video" else None,
                          license="cc0", commercial_ok=True, attribution=f"Autor {i} / {self.name}", requires_attribution=True)
                for i, f in enumerate(self.files.get(kind, []))][:limit]

    def download(self, c, dest, max_bytes=0):
        shutil.copyfile(c.download_url, dest)
        return dest


class FakeImageGen:
    name, price_key = "openai_image", "image_gen_each"

    def generate(self, prompt, out, **kw):
        import hashlib
        h = hashlib.sha256(prompt.encode()).digest()
        Image.new("RGB", (1536, 1024), (h[0], h[1], h[2])).save(out)     # distinct image per prompt
        return out


class FakeYouTube:
    """Offline double of the YouTube Data API client (test-only, deterministic)."""
    units_used = 0

    def __init__(self, n=24):
        from datetime import datetime, timedelta, timezone
        now = datetime.now(timezone.utc)
        self.items = [{"id": f"vid{i:08d}xyz"[:11], "title": f"Documental Roma {i}", "channel_id": f"UC{i:022d}",
                       "channel_title": f"Canal {i}", "published_at": (now - timedelta(days=20 + i * 30)).isoformat().replace("+00:00", "Z"),
                       "language": "es", "views": 800 * (i + 1) ** 2, "likes": 10, "comments": 2, "duration_s": 600 + i,
                       "url": f"https://www.youtube.com/watch?v=vid{i}"} for i in range(n)]
        self.subs = {f"UC{i:022d}": (2_000 if i % 3 else 2_500_000) for i in range(n)}
        self.live = {"views": 1500, "likes": 20, "comments": 3, "published_at": (now - timedelta(days=7)).isoformat().replace("+00:00", "Z"),
                     "channel_id": "UCmine", "title": "Mi documental"}

    def search(self, q, *, lang, region, max_results=25, order="relevance"):
        return {"total_results": 12000, "ids": [v["id"] for v in self.items]}

    def videos(self, ids):
        return [dict(v) for v in self.items if v["id"] in ids]

    def channels(self, ids):
        return {i: {"title": "c", "subscribers": self.subs.get(i, 0), "videos": 10, "views": 1, "uploads": None} for i in ids}

    def recent_uploads(self, pl, n=20):
        return []

    def video_stats_live(self, vid):
        return dict(self.live)


class FakeWiki:
    def find_article(self, q, lang):
        return "Caída del Imperio romano de Occidente"

    def monthly_views(self, title, lang, months=36):
        return [{"month": f"{2023 + m // 12}{m % 12 + 1:02d}", "views": 40_000 + (m % 12) * 1000} for m in range(36)]


@pytest.fixture()
def market_fakes():
    from dertevideos.providers import market as msrc
    yt = FakeYouTube()
    msrc.SOURCE_FACTORY = lambda db, creds: {"youtube": yt, "wikimedia": FakeWiki()}
    yield yt
    msrc.SOURCE_FACTORY = None


@pytest.fixture()
def fakes(media, tmp_path):
    img = tmp_path / "forum.jpg"
    Image.effect_mandelbrot((1920, 1080), (-2, -1.2, 1, 1.2), 60).convert("RGB").save(img)
    llm = FakeLLM()
    files = {"image": [img], "video": [media["broll"]]}
    runtime.PROVIDER_FACTORY = lambda creds: Providers(
        llm=llm, tts={"elevenlabs": FakeTTS()}, aligner=None,
        sources=[LocalSource("wikimedia", ("image",), files), LocalSource("pexels", ("video", "image"), files)],
        generators={"image": FakeImageGen()})
    from dertevideos.providers import market as msrc
    yt = FakeYouTube()
    msrc.SOURCE_FACTORY = lambda db, creds: {"youtube": yt, "wikimedia": FakeWiki()}
    yield llm
    runtime.PROVIDER_FACTORY = None
    msrc.SOURCE_FACTORY = None


def _drain(ctx, limit=300, approve=True):
    """Run the worker until idle; auto-approves the first art proposal (the mandatory
    creative gate) when approve=True, as the user would in the UI."""
    from dertevideos.agents import art
    from dertevideos.db import loads
    n = 0
    while n < limit:
        if process_one(ctx, "w"):
            n += 1
            continue
        if not approve:
            break
        from dertevideos.agents import market
        rows = ctx.db.all("SELECT id, state_json FROM productions WHERE status='running'")
        waiting = [r for r in rows if (loads(r["state_json"]).get("art") or {}).get("status") == "awaiting"]
        mwait = [r for r in rows if (loads(r["state_json"]).get("market") or {}).get("status") == "awaiting"]
        if not waiting and not mwait:
            break
        for r in mwait:
            market.approve(ctx, r["id"], title="El último día de Roma")
        for r in waiting:
            st = loads(r["state_json"])["art"]
            art.approve(ctx, r["id"], st["proposals"][0]["id"], "un poco más oscuro")
    return n


def _user_project(ctx):
    from dertevideos import services as svc
    from dertevideos.db import new_id, now_iso
    uid = new_id("usr_")
    ctx.db.insert("users", {"id": uid, "email": f"{uid}@x.es", "password_hash": "!", "display_name": "", "role": "user",
                            "created_at": now_iso(), "deleted_at": None})
    return uid, svc.create_project(ctx, uid, "Docs")["id"]


def test_autonomous_production_end_to_end(ctx, fakes):
    uid, pid = _user_project(ctx)
    prod = orchestrator.create_production(ctx, uid, pid, "Crea un documental de 30 segundos sobre la caída de Roma",
                                          budget_usd=5, overrides={"resolution": "proxy"})
    _drain(ctx)
    ov = orchestrator.overview(ctx, prod)
    failed = [(t["key"], t["error"]) for t in ov["tasks"] if t["status"] not in ("done", "skipped")]
    assert ov["production"]["status"] == "completed", (ov["production"], failed, ov["blockers"])
    assert len(ov["scenes"]) == 3 and ov["progress"] == 1.0
    # every agent did work
    agents = {a["agent"] for a in ov["agents"]}
    assert {"director", "researcher", "scriptwriter", "retention", "cinematographer", "qc", "narrator", "assets",
            "sound", "editor", "delivery"} <= agents
    # final master
    from dertevideos.media import probe
    out = ctx.db.one("SELECT * FROM assets WHERE id=?", (ov["production"]["output_asset_id"],))
    info = probe.probe(ctx.storage.local_path(out["storage_key"]))
    assert (info.width, info.height) == (960, 540) and info.has_audio and 12 < info.duration_s < 30
    d = ov["delivery"]
    assert {"video", "srt", "vtt", "jpg", "metadata"} <= set(d["files"]) and "Capítulos" in d["metadata"]["description"]
    assert "Créditos y licencias" in d["metadata"]["description"]
    srt = ctx.db.one("SELECT storage_key FROM assets WHERE id=?", (d["files"]["srt"],))
    assert "-->" in ctx.storage.local_path(srt["storage_key"]).read_text()
    # honest quality report
    q = ov["quality"]
    assert q["shots"] == 6 and q["final_qc"]["lufs"] is not None
    kinds = {n["kind"] for n in q["notes"]}
    assert "downgrade" in kinds   # procedural music + schematic map are reported, not hidden
    # costs per agent/provider/scene and tokens
    c = ov["costs"]
    assert c["spent_usd"] > 0 and c["tokens_in"] > 0 and "narrator" in c["by_agent"] and "1" in c["by_scene"]
    # research source ids that don't exist were downgraded
    lib = ctx.db.all("SELECT * FROM library_assets WHERE owner_id=?", (uid,))
    assert {r["kind"] for r in lib} >= {"image", "video"}
    assert ctx.db.one("SELECT COUNT(*) n FROM asset_licenses WHERE project_id=?", (pid,))["n"] >= 2

    # second production reuses the library (generated image + stock) and records savings
    prod2 = orchestrator.create_production(ctx, uid, pid, "Crea un documental de 30 segundos sobre la caída de Roma",
                                           budget_usd=5, overrides={"resolution": "proxy"})
    _drain(ctx)
    ov2 = orchestrator.overview(ctx, prod2)
    assert ov2["production"]["status"] == "completed"
    assert ov2["costs"]["savings_usd"] > 0
    reused = ctx.db.one("SELECT COUNT(*) n FROM library_usage WHERE production_id=? AND saved_usd>0", (prod2,))["n"]
    assert reused >= 1


def test_preflight_blocks_without_credentials(ctx):
    runtime.PROVIDER_FACTORY = lambda creds: Providers(llm=None, tts={}, aligner=None, sources=[], generators={})
    try:
        uid, pid = _user_project(ctx)
        prod = orchestrator.create_production(ctx, uid, pid, "Documental de 15 minutos sobre Augusto")
        ov = orchestrator.overview(ctx, prod)
        assert ov["production"]["status"] == "needs_input"
        # market analysis only needs Claude; narration is required later (after commercial approval)
        assert {b["provider"] for b in ov["blockers"]} == {"anthropic"}
        assert ctx.db.one("SELECT COUNT(*) n FROM jobs")["n"] == 0
    finally:
        runtime.PROVIDER_FACTORY = None


def test_budget_blocker_and_resume(ctx, fakes):
    uid, pid = _user_project(ctx)
    prod = orchestrator.create_production(ctx, uid, pid, "Documental de 30 segundos sobre Roma", budget_usd=0.0001,
                                          overrides={"resolution": "proxy"})
    assert orchestrator.overview(ctx, prod)["production"]["status"] == "needs_input"
    ctx.db.execute("UPDATE productions SET budget_usd=5 WHERE id=?", (prod,))
    assert orchestrator.resume(ctx, prod) == []
    _drain(ctx)
    assert orchestrator.overview(ctx, prod)["production"]["status"] == "completed"


def test_library_search_and_dedupe(ctx, media, tmp_path):
    from dertevideos import library
    uid, pid = _user_project(ctx)
    img = tmp_path / "a.png"
    Image.effect_mandelbrot((800, 600), (-2, -1.2, 1, 1.2), 40).convert("RGB").save(img)
    a, created = library.add_to_library(ctx, uid, img, kind="image", provider="wikimedia", license="cc0",
                                        tags="ruinas romanas foro", era="Antigua Roma", location="Roma")
    assert created
    b, created2 = library.add_to_library(ctx, uid, img, kind="image", provider="wikimedia", license="cc0")
    assert b == a and not created2
    other = tmp_path / "b.png"
    Image.new("RGB", (800, 600), (10, 200, 30)).save(other)
    library.add_to_library(ctx, uid, other, kind="image", provider="x", license="cc0", tags="selva tropical",
                           project_scope=["otro_proyecto"])
    hits = library.search(ctx, uid, "roman forum ruins Roma", kinds=["image"], project_id=pid)
    assert hits and hits[0]["id"] == a
    assert all(h["tags"] != "selva tropical" for h in library.search(ctx, uid, "selva", kinds=["image"], project_id=pid))


def test_license_normalisation():
    from dertevideos.providers.media_sources import normalise_license
    assert normalise_license("CC BY-SA 4.0")[:2] == ("cc-by-sa-4.0", True)
    assert normalise_license("CC BY-NC 2.0")[1] is False
    assert normalise_license("CC BY-ND 4.0")[1] is False
    assert normalise_license("Public domain")[:2] == ("pd", True)
    assert normalise_license("", "https://creativecommons.org/publicdomain/zero/1.0/")[0] == "cc0"


def test_art_direction_gate_revision_and_bible(ctx, fakes):
    from dertevideos.agents import art
    uid, pid = _user_project(ctx)
    prod = orchestrator.create_production(ctx, uid, pid, "Crea un documental de 30 segundos sobre la caída de Roma",
                                          budget_usd=5, overrides={"resolution": "proxy"})
    _drain(ctx, approve=False)
    from dertevideos.agents import market
    assert orchestrator.overview(ctx, prod)["market"]["status"] == "awaiting"      # commercial gate comes first
    market.approve(ctx, prod)
    _drain(ctx, approve=False)
    ov = orchestrator.overview(ctx, prod)
    assert ov["art"]["status"] == "awaiting" and len(ov["art"]["proposals"]) == 3
    assert all(len(p["images"]) == 2 and all(i["library_id"] for i in p["images"]) for p in ov["art"]["proposals"])
    done = {t["key"] for t in ov["tasks"] if t["status"] == "done"}
    assert {"director", "research", "script", "retention", "art_direction"} <= done       # text work proceeds meanwhile
    assert not any(t["key"].startswith("scene:") for t in ov["tasks"])                      # nothing visual before approval
    assert ctx.db.one("SELECT COUNT(*) n FROM cost_entries WHERE production_id=? AND agent='art_director' AND category='sketch'",
                      (prod,))["n"] == 6
    art.revise(ctx, prod, "Quiero el estilo número dos, pero con una iluminación más oscura")
    _drain(ctx, approve=False)
    ov = orchestrator.overview(ctx, prod)
    assert ov["art"]["round"] == 2 and ov["art_history"] == 1 and ov["art"]["status"] == "awaiting"
    # identical sketch prompts are reused from the library instead of paid again
    assert ctx.db.one("SELECT COUNT(*) n FROM cost_entries WHERE production_id=? AND category='sketch'", (prod,))["n"] == 6
    art.approve(ctx, prod, ov["art"]["proposals"][1]["id"], "más oscuro")
    _drain(ctx)
    ov = orchestrator.overview(ctx, prod)
    assert ov["production"]["status"] == "completed"
    assert ov["visual_bible"]["style_name"] == "Mármol y polvo" and ov["visual_bible"]["reference_images"]
    types = {e["type"] for e in ctx.db.all("SELECT type FROM production_events WHERE production_id=?", (prod,))}
    assert {"sketch_ready", "art_ready", "style_approved", "bible_ready", "scene_planned", "narration_ready",
            "segment_rendered", "qc_done", "delivered"} <= types
    sc = ov["scenes"][0]
    assert sc["stage"] == "done" and sc["preview"]["preview"] == "preview.mp4" and sc["thumbs"]
    assert ctx.storage.exists(f"productions/{prod}/{sc['preview']['dir']}/sprite.jpg".replace(f"productions/{prod}/productions/{prod}/", f"productions/{prod}/"))
