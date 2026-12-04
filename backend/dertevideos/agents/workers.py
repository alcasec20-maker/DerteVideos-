"""The 12 production agents. Each function does real work and returns a
structured output stored in production_tasks.output_json (the shared memory)."""
from __future__ import annotations

import json
import os
import re
import shutil

import requests
import subprocess
import tempfile
from pathlib import Path

from .. import library
from ..db import dumps, loads, new_id, now_iso
from ..media import analysis, motion, probe as probe_mod, qc as qc_mod, segments as seg
from ..media.music import procedural_pad
from ..planner import costs
from ..planner.interpret import parse_request
from ..providers.tts import estimate_word_timings
from . import prompts, schemas
from .research_tools import wikipedia_sources
from .runtime import BlockerError, Runtime, availability

WPM_ES = 145  # documentary narration, Spanish


class AgentError(Exception):
    pass



def market_brief(rt, role: str) -> dict | None:
    """The approved Derte Intelligence strategy, trimmed to what each agent needs."""
    m = (rt.spec.get("market") or {}).get("strategy")
    if not m:
        return None
    keys = {"director": ("titles", "recommended_duration_min", "structure", "hook_30s", "audience", "differentiation"),
            "script": ("hook_30s", "structure", "key_moments", "retention_strategy", "differentiation"),
            "retention": ("hook_30s", "retention_strategy", "key_moments"),
            "art": ("thumbnails", "differentiation", "audience"),
            "metadata": ("titles", "description", "keywords", "thumbnails", "shorts")}[role]
    out = {k: m.get(k) for k in keys if m.get(k)}
    chosen = (rt.spec.get("market") or {}).get("chosen_title")
    if chosen:
        out["titulo_aprobado"] = chosen
    notes = (rt.spec.get("market") or {}).get("notes")
    if notes:
        out["indicaciones_usuario"] = notes
    out["regla"] = "Sin títulos engañosos ni promesas que el vídeo no cumpla; contenido original y no repetitivo."
    return out

def _words(text: str) -> int:
    return len(text.split())


def all_scenes(rt: Runtime) -> list[dict]:
    return rt.task_output("qc_review").get("scenes", [])


def scene_data(rt: Runtime, n: int) -> dict:
    for s in all_scenes(rt):
        if s["scene"] == n:
            return s
    raise AgentError(f"escena {n} no encontrada")


# ============================================================ 01 Director
def director(rt: Runtime, task: dict, hb) -> dict:
    cmd = rt.prod["command"]
    req = parse_request(cmd)
    o = rt.spec.get("overrides", {})
    explicit_duration = not any("duración" in w for w in req.warnings)
    if o.get("duration_s"):
        req.duration_s, explicit_duration = float(o["duration_s"]), True
    avail = availability(rt.creds, rt.providers)
    hb(0.2, "definiendo la producción")
    data = rt.llm("director", system=prompts.DIRECTOR, tool="production_spec", schema=schemas.DIRECTOR, task_id=task["id"],
                  prompt={"orden": cmd, "parametros_detectados": req.to_dict(), "proveedores_disponibles": avail,
                          "valores_por_defecto": {"formato": "documental YouTube 10–12 min", "resolucion": "3840x2160",
                                                  "aspecto": "16:9", "idioma": "es-ES"},
                          "preferencias_usuario": {k: o[k] for k in ("style", "language", "duration_s") if o.get(k)},
                          "estrategia_mercado": market_brief(rt, "director")}, max_tokens=9000)
    duration = req.duration_s if explicit_duration else min(720.0, max(600.0, float(data.get("duration_s") or 660)))
    duration = max(30.0, min(3600.0, duration))
    settings = {
        "duration_s": duration,
        "aspect": o.get("aspect") or (req.aspect if re.search(r"9:16|vertical|tiktok|shorts|reels", cmd, re.I) else "16:9"),
        "resolution": o.get("resolution") or ("1080p" if re.search(r"1080", cmd) else "4k"),
        "fps": int(o.get("fps") or (req.fps if re.search(r"\d+\s*fps", cmd, re.I) else 24)),
        "language": o.get("language") or req.language or "es-ES",
        "burn_subtitles": bool(o.get("burn_subtitles", False)),
        "quality_crf": int(o.get("quality_crf", 17)),
    }
    data["duration_s"] = duration
    chosen = (rt.spec.get("market") or {}).get("chosen_title")
    if chosen:
        data["title"] = chosen
    spec = {**rt.spec, "director": data, "settings": settings}
    rt.ctx.db.execute("UPDATE productions SET spec_json=?, updated_at=? WHERE id=?", (dumps(spec), now_iso(), rt.pid))
    rt.spec = spec
    if not avail["sources"] or (not avail["generators"] and len(avail["sources"]) <= 2):
        rt.note("providers", "Pocos proveedores visuales configurados: más planos usarán animaciones propias.")
    return data


# ============================================================ 02 Researcher
def researcher(rt: Runtime, task: dict, hb) -> dict:
    d = rt.spec["director"]
    queries = [d["title"]] + list(d.get("research_questions", []))[:5]
    hb(0.1, "consultando fuentes (Wikipedia)")
    sources, errors = wikipedia_sources(queries)
    if not sources:
        rt.note("research", "No se pudo acceder a fuentes externas; el dossier se basa en el conocimiento del modelo y "
                            "marca los hechos como no verificados.")
    hb(0.5, f"analizando {len(sources)} fuentes")
    total, chunks = 0, []
    for s in sources:
        part = {"id": s["id"], "title": s["title"], "lang": s["lang"], "extract": s["extract"][:max(800, 45000 // max(1, len(sources)))]}
        total += len(part["extract"])
        chunks.append(part)
    dossier = rt.llm("researcher", system=prompts.RESEARCHER, tool="research_dossier", schema=schemas.RESEARCH, task_id=task["id"],
                     prompt={"orden": rt.prod["command"], "produccion": {"titulo": d["title"], "actos": d.get("acts")},
                             "fuentes": chunks}, max_tokens=8000)
    valid = {s["id"] for s in sources}
    for f in dossier.get("facts", []):
        bad = [x for x in f.get("source_ids", []) if x not in valid]
        if bad:
            f["source_ids"] = [x for x in f["source_ids"] if x in valid]
            if not f["source_ids"] and f.get("certainty") == "documentado":
                f["certainty"] = "debatido"
    dossier["sources"] = [{k: s[k] for k in ("id", "title", "url", "lang")} for s in sources]
    dossier["source_errors"] = errors[:10]
    return dossier


# ============================================================ 03 Scriptwriter
def _renumber(script: dict) -> dict:
    n = 1
    for sq in script.get("sequences", []):
        for sc in sq.get("scenes", []):
            sc["scene"] = n
            n += 1
    return script


def _flat(script: dict) -> list[dict]:
    return [{**sc, "seq": sq["seq"], "seq_title": sq["title"]} for sq in script.get("sequences", []) for sc in sq.get("scenes", [])]


def scriptwriter(rt: Runtime, task: dict, hb) -> dict:
    d, dossier = rt.spec["director"], rt.task_output("research")
    dur = rt.settings["duration_s"]
    target = int(dur / 60 * WPM_ES)
    system = prompts.SCRIPTWRITER.format(wpm=WPM_ES, words=target)
    payload = {"produccion": d, "dossier": {k: dossier.get(k) for k in ("summary", "facts", "timeline", "characters", "places")},
               "duracion_s": dur, "palabras_objetivo": target, "estrategia_mercado": market_brief(rt, "script")}
    hb(0.2, f"escribiendo guion (~{target} palabras)")
    script = rt.llm("scriptwriter", system=system, tool="documentary_script", schema=schemas.SCRIPT, heavy=True,
                    task_id=task["id"], prompt=payload, max_tokens=min(32000, 4000 + target * 4))
    words = sum(_words(s["narration"]) for s in _flat(script))
    if not 0.8 * target <= words <= 1.2 * target:
        hb(0.6, f"ajustando extensión ({words}→{target} palabras)")
        payload["guion_actual"] = script
        payload["correccion"] = f"El guion tiene {words} palabras y debe tener {target} (±10%). Ajusta sin perder calidad."
        script = rt.llm("scriptwriter", system=system, tool="documentary_script", schema=schemas.SCRIPT, heavy=True,
                        task_id=task["id"], prompt=payload, max_tokens=min(32000, 4000 + target * 4))
        words = sum(_words(s["narration"]) for s in _flat(script))
        if not 0.75 * target <= words <= 1.25 * target:
            rt.note("script", f"El guion final tiene {words} palabras frente a {target} objetivo; la duración real seguirá a la narración.")
    script = _renumber(script)
    script["word_count"] = words
    return script


# ============================================================ 11 Retention
def retention(rt: Runtime, task: dict, hb) -> dict:
    script = rt.task_output("script")
    hb(0.2, "revisando gancho, ritmo y recompensas")
    review = rt.llm("retention", system=prompts.RETENTION, tool="retention_review", schema=schemas.RETENTION,
                    task_id=task["id"], prompt={"guion": script, "duracion_s": rt.settings["duration_s"],
                                                "estrategia_mercado": market_brief(rt, "retention")}, max_tokens=10000)
    by_scene = {e["scene"]: e for e in review.get("edits", []) if e.get("new_narration")}
    total_words = script.get("word_count") or 1
    remove = set(review.get("remove_scenes", []))
    removed_words = sum(_words(s["narration"]) for s in _flat(script) if s["scene"] in remove)
    if removed_words > 0.15 * total_words:
        remove = set()
        rt.note("retention", "Se ignoraron eliminaciones de escenas que recortaban más del 15% del guion.")
    for sq in script["sequences"]:
        sq["scenes"] = [sc for sc in sq["scenes"] if sc["scene"] not in remove]
        for sc in sq["scenes"]:
            if sc["scene"] in by_scene:
                sc["narration"] = by_scene[sc["scene"]]["new_narration"]
                sc["retention_edit"] = by_scene[sc["scene"]]["kind"]
    script["sequences"] = [sq for sq in script["sequences"] if sq["scenes"]]
    return {"script": _renumber(script), "review": review, "applied_edits": len(by_scene), "removed": sorted(remove)}


# ============================================================ 04 Cinematographer
STILL = {"stock_image", "archive_image", "generated_image"}


def _enforce_variety(scenes: list[dict]) -> int:
    """No more than two consecutive stills without movement variety; alternate camera moves."""
    fixes, run, last_cam = 0, 0, None
    cams = ["push_in", "pan_right", "pull_out", "pan_left", "drift", "tilt_up"]
    for sc in scenes:
        for sh in sc["shots"]:
            if sh["visual_type"] in STILL:
                run += 1
                if sh.get("camera") in (None, "static") or sh.get("camera") == last_cam:
                    sh["camera"] = cams[(cams.index(last_cam) + 1) % len(cams)] if last_cam in cams else "push_in"
                    fixes += 1
                if run > 2 and sh["visual_type"] != "generated_image":
                    sh["visual_type"] = "stock_video"   # break slideshow runs with motion footage
                    fixes += 1
                    run = 0
            else:
                run = 0
            last_cam = sh.get("camera")
            sh["weight"] = max(0.3, float(sh.get("weight") or 1))
            sh["speed"] = min(1.5, max(0.5, float(sh.get("speed") or 1)))
    return fixes


def cinematographer(rt: Runtime, task: dict, hb) -> dict:
    d = rt.spec["director"]
    flat = _flat(rt.task_output("retention")["script"])
    dossier = rt.task_output("research")
    out_scenes = []
    batch = 10
    for i in range(0, len(flat), batch):
        part = flat[i:i + batch]
        hb(0.1 + 0.8 * i / max(1, len(flat)), f"storyboard escenas {part[0]['scene']}–{part[-1]['scene']}")
        sb = rt.llm("cinematographer", system=prompts.CINEMATOGRAPHER, tool="storyboard", schema=schemas.STORYBOARD,
                    task_id=task["id"], prompt={"biblia_de_estilo": d["style_bible"], "biblia_visual": rt.spec.get("visual_bible"),
                                                "estrategia_visual": d.get("visual_strategy"),
                                                "lugares": dossier.get("places", []), "cronologia": dossier.get("timeline", []),
                                                "proveedores": availability(rt.creds, rt.providers),
                                                "escenas": [{k: s.get(k) for k in ("scene", "seq_title", "narration", "visual_intent", "emotion")}
                                                            for s in part]}, max_tokens=16000)
        got = {s["scene"]: s for s in sb.get("scenes", [])}
        for s in part:
            sc = got.get(s["scene"])
            if not sc or not sc.get("shots"):
                sc = {"scene": s["scene"], "grade": d["style_bible"].get("default_grade", "neutral"), "transition_out": "dissolve",
                      "j_cut": False, "music": {"mood": "epic", "intensity": 0.5}, "sfx": [],
                      "shots": [{"visual_type": "stock_video", "description": s.get("visual_intent", ""),
                                 "search_query": s.get("visual_intent", "")[:80], "camera": "drift", "weight": 1}]}
                rt.note("storyboard", "Storyboard incompleto del modelo; plano genérico generado", s["scene"])
            out_scenes.append(sc)
    fixes = _enforce_variety(out_scenes)
    return {"scenes": out_scenes, "variety_fixes": fixes}


# ============================================================ 12 QC (editorial review, before narration)
def qc_review(rt: Runtime, task: dict, hb) -> dict:
    script = rt.task_output("retention")["script"]
    sb = {s["scene"]: s for s in rt.task_output("storyboard")["scenes"]}
    flat = _flat(script)
    hb(0.2, "revisión editorial e histórica")
    review = rt.llm("qc", system=prompts.QC_REVIEW, tool="qc_review", schema=schemas.QC_REVIEW, task_id=task["id"],
                    prompt={"dossier": {k: rt.task_output("research").get(k) for k in ("facts", "timeline")},
                            "escenas": [{"scene": s["scene"], "narration": s["narration"],
                                         "shots": [x.get("description") for x in sb.get(s["scene"], {}).get("shots", [])]} for s in flat]},
                    max_tokens=8000)
    fixes = {i["scene"]: i["fixed_narration"] for i in review.get("issues", [])
             if i.get("severity") in ("alta", "media") and i.get("fixed_narration")}
    scenes = []
    for s in flat:
        b = sb.get(s["scene"], {})
        scenes.append({"scene": s["scene"], "seq": s["seq"], "seq_title": s["seq_title"],
                       "narration": fixes.get(s["scene"], s["narration"]), "delivery": s.get("delivery", {}),
                       "emotion": s.get("emotion", ""), "shots": b.get("shots", []),
                       "grade": b.get("grade") or rt.spec["director"]["style_bible"].get("default_grade", "neutral"),
                       "transition_out": b.get("transition_out", "dissolve"), "j_cut": bool(b.get("j_cut")),
                       "music": b.get("music", {"mood": "epic", "intensity": 0.5}), "sfx": b.get("sfx", []),
                       "qc_fixed": s["scene"] in fixes})
    if scenes:
        scenes[0]["fade_in_black"] = True
        scenes[-1]["fade_out_black"] = True
    from .orchestrator import expand_scenes
    expand_scenes(rt, scenes)
    return {"scenes": scenes, "issues": review.get("issues", []), "applied_fixes": len(fixes)}


# ============================================================ 08 Narrator
def _pick_voice(rt: Runtime, name: str, prov) -> str | None:
    v = rt.spec.get("voice", {}).get(name) or os.environ.get("ELEVENLABS_VOICE_ID") if name == "elevenlabs" else rt.spec.get("voice", {}).get(name)
    if v or name != "elevenlabs":
        return v
    chosen = rt.state().get("voice_choice")
    if chosen:
        return chosen
    try:
        chosen = prov.pick_spanish_voice()
    except Exception as e:  # noqa: BLE001
        rt.note("provider", f"No se pudo listar voces de ElevenLabs ({type(e).__name__})")
        return None
    if chosen:
        rt.set_state("voice_choice", chosen)
    return chosen


def narrator(rt: Runtime, task: dict, hb) -> dict:
    """Per-scene narration with Spanish (Spain) voice, emotional direction, continuity
    (previous/next text), word timestamps, content-addressed cache and forced regeneration."""
    import hashlib
    n = task["scene"]
    scenes = all_scenes(rt)
    idx = next(i for i, s in enumerate(scenes) if s["scene"] == n)
    sc = scenes[idx]
    text = sc["narration"].strip()
    tts = rt.providers.tts
    if not tts:
        raise BlockerError("credentials", "Falta un proveedor de narración (ELEVENLABS_API_KEY u OPENAI_API_KEY).",
                           provider="elevenlabs")
    name = "elevenlabs" if "elevenlabs" in tts else next(iter(tts))
    prov = tts[name]
    voice = _pick_voice(rt, name, prov)
    dl = sc.get("delivery") or {}
    inten = float(dl.get("intensity", 0.5))
    style = {"instructions": (f"Narrador de documental en castellano peninsular. Ritmo {dl.get('pace', 'medio')}, intensidad "
                              f"{inten}. {dl.get('pauses', '')} Enfatiza: {', '.join(dl.get('emphasis', []))}."),
             "stability": round(max(0.25, 0.6 - 0.3 * inten), 2), "style": round(min(0.6, 0.15 + 0.4 * inten), 2),
             "speed": 0.95 if "lent" in str(dl.get("pace", "")).lower() else 1.0, "language_code": "es",
             "previous_text": scenes[idx - 1]["narration"] if idx > 0 else "",
             "next_text": scenes[idx + 1]["narration"] if idx + 1 < len(scenes) else ""}
    key = hashlib.sha256(json.dumps([name, voice, getattr(prov, "DEFAULT_MODEL", getattr(prov, "model", "")),
                                     style, text], sort_keys=True).encode()).hexdigest()
    force = bool(task.get("input", {}).get("force"))
    cached = None if force else rt.ctx.db.one("SELECT * FROM narration_cache WHERE cache_key=? AND owner_id=?", (key, rt.owner))
    if cached and rt.ctx.storage.exists(cached["storage_key"]):
        rt.ctx.db.execute("UPDATE narration_cache SET hits=hits+1 WHERE cache_key=?", (key,))
        rt.set_state(f"savings.n{n}", cached["cost_usd"])
        hb(1.0, "narración en caché")
        return {"key": cached["storage_key"], "duration": cached["duration_s"], "words": loads(cached["words_json"], []),
                "timing_source": cached["timing_source"], "provider": cached["provider"], "voice": voice, "cached": True}
    est = len(text) / 1000 * costs.prices()[prov.price_key]
    rid = rt.require_budget("narrator", est, f"La narración de la escena {n}", provider=name)
    work = rt.workdir("narration")
    hb(0.2, f"sintetizando ({name})")
    try:
        res = prov.synthesize(text, work / f"scene_{n:03d}_{key[:8]}", voice=voice, language=rt.settings.get("language", "es-ES"),
                              style=style)
    except Exception:
        from .. import budget
        budget.release(rt.ctx, rid)
        raise
    rt.charge("narrator", name, "tts", est, scene=n, task_id=task["id"], chars=len(text), reservation=rid)
    info = probe_mod.probe(res.path, rt.ctx.settings.ffprobe_bin)
    words, source = res.words, res.timing_source
    if not words and rt.providers.aligner:
        hb(0.6, "alineando palabras (Whisper)")
        try:
            words = rt.providers.aligner.align(res.path, rt.settings.get("language", "es-ES"))
            rt.charge("narrator", "openai_asr", "asr", (info.duration_s or 0) / 60 * costs.prices()["asr_per_minute"],
                      scene=n, task_id=task["id"])
            source = "asr"
        except Exception as e:  # noqa: BLE001
            rt.note("timing", f"Alineación ASR fallida: {e}", n)
    if not words:
        sil = analysis.detect_silences(res.path, noise_db=-38, min_dur=0.18, duration=info.duration_s)
        words = estimate_word_timings(text, analysis.speech_segments(info.duration_s or 0, sil, pad=0.0, min_len=0.1),
                                      info.duration_s or 0)
        source = "estimated"
        rt.note("timing", "Marcas de tiempo estimadas (sin proveedor ni ASR): subtítulos aproximados", n)
    skey = f"narration/{rt.owner}/{key}{res.path.suffix}"
    rt.ctx.storage.put_file(skey, res.path)
    rt.ctx.db.execute("INSERT OR REPLACE INTO narration_cache (cache_key, owner_id, provider, storage_key, duration_s, words_json, "
                      "timing_source, cost_usd, hits, created_at) VALUES (?,?,?,?,?,?,?,?,0,?)",
                      (key, rt.owner, name, skey, info.duration_s, dumps(words), source, est, now_iso()))
    rt.event("narration_ready", f"Narración lista · escena {n} ({info.duration_s or 0:.1f} s)", scene=n, agent="narrator")
    return {"key": skey, "duration": info.duration_s, "words": words, "timing_source": source, "provider": name, "voice": voice}


# ============================================================ 05/06/07 Assets, generation, animation
SOURCE_PRIORITY = {
    "archive_image": ["wikimedia", "pixabay", "internet_archive"],
    "stock_image": ["pixabay", "wikimedia", "pexels"],
    "stock_video": ["pixabay", "wikimedia", "internet_archive", "pexels"],
}


def _overlap(q: str, text: str) -> float:
    a = set(re.findall(r"\w{3,}", q.lower()))
    b = set(re.findall(r"\w{3,}", text.lower()))
    return len(a & b) / max(1, len(a))


def _used_in_production(rt: Runtime) -> set[str]:
    return {r["library_asset_id"] for r in rt.ctx.db.all("SELECT library_asset_id FROM library_usage WHERE production_id=?", (rt.pid,))}


def _record_license(rt: Runtime, lib: dict) -> None:
    if rt.ctx.db.one("SELECT 1 FROM asset_licenses WHERE project_id=? AND provider_asset_id=? AND provider=?",
                     (rt.project_id, lib["id"], lib["provider"])):
        return
    rt.ctx.db.insert("asset_licenses", {
        "id": new_id(), "asset_id": None, "project_id": rt.project_id, "provider": lib["provider"],
        "provider_asset_id": lib["id"], "source_url": lib.get("source_url"), "license_type": lib["license"],
        "license_status": "verified" if lib["license"] not in ("unknown",) else "unknown",
        "attribution": lib.get("attribution"), "notes": f"producción {rt.pid}", "created_at": now_iso()})


def _resolved(lib: dict, rt: Runtime, *, provider_note: str = "", in_s: float = 0.0) -> dict:
    t = "video" if lib["kind"] in ("video", "animation") else "image"
    return {"type": t if lib["kind"] != "animation" else "motion", "library_id": lib["id"],
            "path": str(library.local_path(rt.ctx, lib["id"])), "in_s": in_s, "src_duration": lib.get("duration_s"),
            "width": lib.get("width"), "height": lib.get("height"), "provider": lib["provider"], "license": lib["license"],
            "has_audio": False, "note": provider_note}


def _screen_with_vision(rt: Runtime, cands: list, q: str, scene: int, work: Path) -> tuple[object | None, dict | None]:
    """Download small previews of the top candidates and let the vision model pick the
    most relevant one without watermark/burned text. Returns (candidate, analysis)."""
    best, best_a = None, None
    for i, c in enumerate(cands[:3]):
        if not c.preview_url:
            continue
        try:
            r = requests.get(c.preview_url, timeout=20)
            if r.status_code != 200 or len(r.content) > 6_000_000:
                continue
            pv = work / f"pv_{i}.jpg"
            pv.write_bytes(r.content)
        except requests.RequestException:
            continue
        a = rt.vision([pv], q, scene=scene)
        if a is None:
            return None, None          # vision unavailable: caller falls back to lexical choice
        ok = a["relevance"] >= 0.45 and not a["watermark"] and a["quality"] >= 3
        if ok and (best_a is None or a["relevance"] > best_a["relevance"]):
            best, best_a = c, a
    return best, best_a


def find_media(rt: Runtime, shot: dict, kind: str, scene: int, need_s: float, exclude: set[str]) -> dict | None:
    q = shot.get("search_query") or shot.get("description", "")
    lib_kind = "video" if kind == "stock_video" else "image"
    used = _used_in_production(rt) | exclude
    qtext = f"{q} {shot.get('description', '')}"
    qv = rt.semantic(qtext)
    hits = library.search(rt.ctx, rt.owner, qtext, kinds=[lib_kind], project_id=rt.project_id, era=shot.get("era"),
                          location=shot.get("location"), exclude=used, limit=3, min_score=0.30 if qv is not None else 0.22,
                          query_vec=qv)
    if hits:
        h = hits[0]
        saved = library.record_usage(rt.ctx, h["id"], production_id=rt.pid, project_id=rt.project_id, scene=scene, reused=True)
        if saved:
            rt.set_state(f"savings.s{scene}_{h['id'][-6:]}", saved)
        _record_license(rt, h)
        return _resolved(h, rt, provider_note=f"biblioteca (reutilizado, score {h['score']})")
    by_name = {s.name: s for s in rt.providers.sources}
    for name in SOURCE_PRIORITY.get(kind, []):
        src = by_name.get(name)
        if not src or lib_kind not in src.kinds:
            continue
        try:
            cands = src.search(q, lib_kind, limit=8)
        except Exception as e:  # noqa: BLE001
            rt.note("provider", f"{name}: búsqueda fallida ({type(e).__name__})", scene)
            continue
        cands = [c for c in cands if c.commercial_ok and c.download_url or (c.provider == "envato")]
        if not cands:
            continue

        def score(c):
            short = min(c.width or 0, c.height or 0)
            res = 0.3 if short >= 2160 else 0.12 if short >= 1080 else -0.2        # 4K first
            dur = 0 if lib_kind == "image" or not c.duration_s else (0.1 if c.duration_s >= need_s else -0.1)
            return _overlap(q, f"{c.title} {c.description} {' '.join(c.tags)}") + res + dur

        cands.sort(key=score, reverse=True)
        tmp = Path(tempfile.mkdtemp(dir=rt.workdir("downloads")))
        analysis_v = None
        best, analysis_v = _screen_with_vision(rt, cands, qtext, scene, tmp)
        if best is None and analysis_v is None and rt.providers.openai and any(c.preview_url for c in cands[:3]):
            # vision ran and rejected every candidate (irrelevant/watermarked): try the next source
            pass
        if best is None:
            if rt.providers.openai and any(c.preview_url for c in cands[:3]) and rt.state().get("vision_error_noted") is not True:
                rt.note("assets", f"{name}: candidatos descartados por relevancia/calidad visual para «{q[:60]}»", scene)
                shutil.rmtree(tmp, ignore_errors=True)
                continue
            best = cands[0]
        try:
            ext = Path(best.download_url.split("?")[0]).suffix or (".mp4" if lib_kind == "video" else ".jpg")
            path = src.download(best, tmp / f"{name}_{best.provider_asset_id}{ext[:6]}")
            desc = f"{best.title}. {best.description}"
            tags = [q, *best.tags]
            if analysis_v:
                desc = f"{analysis_v['description']} {desc}"
                tags += analysis_v["tags"]
            lid, _ = library.add_to_library(
                rt.ctx, rt.owner, path, kind=lib_kind, provider=name, license=best.license, provider_asset_id=best.provider_asset_id,
                source_url=best.page_url or best.download_url, license_url=best.license_url, attribution=best.attribution,
                commercial_ok=best.commercial_ok, requires_attribution=best.requires_attribution,
                tags=tags, description=desc, era=(analysis_v or {}).get("era") or shot.get("era"),
                location=(analysis_v or {}).get("location") or shot.get("location"), acquisition_cost_usd=best.cost_usd)
            if analysis_v:
                rt.ctx.db.execute("UPDATE library_assets SET vision_json=? WHERE id=?", (dumps(analysis_v), lid))
        except Exception as e:  # noqa: BLE001
            rt.note("provider", f"{name}: descarga fallida ({type(e).__name__})", scene)
            continue
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        lib = rt.ctx.db.one("SELECT * FROM library_assets WHERE id=?", (lid,))
        library.record_usage(rt.ctx, lid, production_id=rt.pid, project_id=rt.project_id, scene=scene)
        _record_license(rt, lib)
        in_s = 0.0
        if lib_kind == "video" and lib["duration_s"]:
            try:   # fragment selection: longest detected shot that fits
                p = library.local_path(rt.ctx, lid)
                shots = analysis.shots_from_cuts(lib["duration_s"], analysis.detect_scenes(p, ffmpeg_bin=rt.ctx.settings.ffmpeg_bin))
                fit = [s for s in shots if s[1] - s[0] >= need_s] or shots
                in_s = max(fit, key=lambda s: s[1] - s[0])[0] if fit else 0.0
            except Exception:  # noqa: BLE001
                in_s = 0.0
        return _resolved(lib, rt, provider_note=name, in_s=in_s)
    wants_envato = "envato" in (rt.prod["command"] + " " + rt.spec["director"].get("visual_strategy", "")).lower()
    if wants_envato and not rt.creds.has("envato"):
        rt.ctx.db.insert("acquisition_queue", {"id": new_id(), "owner_id": rt.owner, "production_id": rt.pid, "scene": scene,
                                               "provider": "envato_elements", "query": q[:300],
                                               "reason": "Envato Elements no ofrece descarga automatizada; importa el recurso con su licencia.",
                                               "status": "pending", "library_asset_id": None, "created_at": now_iso()})
    return None

def _image_price(rt: Runtime) -> tuple[float, str]:
    from ..providers.openai_suite import PRICE
    q = {"economy": "low", "balanced": "medium"}.get(rt.spec.get("quality_mode", "maximum"), "high")
    return PRICE[f"image_{q}"], q


def generate_image(rt: Runtime, shot: dict, scene: int, task_id: str) -> dict | None:
    gen = rt.providers.generators.get("image")
    prompt = shot.get("generation_prompt") or shot.get("description", "")
    sb = rt.spec["director"]["style_bible"]
    looks = "; ".join(f"{c['name']}: {c['look']}" for c in sb.get("characters", []) if c["name"].lower() in prompt.lower())
    master = sb.get("master_prompt_image") or ("Fotograma cinematográfico realista de película histórica, lente anamórfica, luz motivada, "
                                               "profundidad de campo, texturas y vestuario fieles a la época")
    avoid = "; ".join(sb.get("avoid", [])[:8])
    full = (f"{master}. {prompt}. Estilo: {sb.get('visual_style', '')}. Paleta: {sb.get('palette', '')}. {looks}. "
            f"Composición 16:9, sin texto, sin marcas de agua. Evitar: {avoid}.")
    qv = rt.semantic(prompt, agent="generator")
    hits = library.search(rt.ctx, rt.owner, prompt, kinds=["image"], project_id=rt.project_id, exclude=_used_in_production(rt),
                          limit=1, min_score=0.5 if qv is not None else 0.45, query_vec=qv)
    if hits and hits[0]["provider"] in ("openai_image", "runway"):
        h = hits[0]
        library.record_usage(rt.ctx, h["id"], production_id=rt.pid, project_id=rt.project_id, scene=scene, reused=True)
        rt.set_state(f"savings.g{scene}_{h['id'][-6:]}", h["acquisition_cost_usd"])
        return _resolved(h, rt, provider_note="recreación reutilizada de la biblioteca")
    if not gen:
        return None
    price, quality = _image_price(rt)
    rid, why = rt.reserve("generator", gen.name, price)
    if not rid:
        rt.note("budget", f"Generación de imagen omitida: {why}", scene)
        return None
    out = Path(tempfile.mkdtemp(dir=rt.workdir("generated"))) / f"gen_s{scene}.png"
    ok = False
    refs = []
    for lid in (sb.get("reference_images") or [])[:3]:
        try:
            refs.append(library.local_path(rt.ctx, lid))
        except KeyError:
            pass
    for attempt in range(2):
        try:
            if refs and hasattr(gen, "generate_with_refs") and attempt == 0:
                try:
                    gen.generate_with_refs(full, refs, out, quality=quality)   # visual consistency with approved sketches
                except Exception:  # noqa: BLE001 - fall back to plain generation
                    gen.generate(full, out, quality=quality)
            else:
                gen.generate(full, out, quality=quality)
            ok = True
            break
        except TypeError:
            gen.generate(full, out)
            ok = True
            break
        except Exception as e:  # noqa: BLE001
            if attempt == 1:
                rt.note("provider", f"Generación de imagen fallida: {e}", scene)
    if not ok:
        from .. import budget
        budget.release(rt.ctx, rid)
        return None
    rt.charge("generator", gen.name, "image_gen", price, scene=scene, task_id=task_id, reservation=rid, quality=quality)
    rt.event("image_generated", f"Recreación generada · escena {scene}", scene=scene, agent="generator")
    lid, _ = library.add_to_library(rt.ctx, rt.owner, out, kind="image", provider=gen.name, license="generated",
                                    tags=["recreación", "generated", *(shot.get("search_query") or "").split()],
                                    description=prompt, era=shot.get("era"), location=shot.get("location"),
                                    style=sb.get("visual_style"), acquisition_cost_usd=price)
    a = rt.vision([out], prompt, agent="generator", scene=scene)
    if a:
        rt.ctx.db.execute("UPDATE library_assets SET vision_json=? WHERE id=?", (dumps(a), lid))
        if a["ai_artifacts"] or a["burned_text"]:
            rt.note("qc", f"Recreación con posibles artefactos de IA (escena {scene}); se evitará en planos largos", scene)
    lib = rt.ctx.db.one("SELECT * FROM library_assets WHERE id=?", (lid,))
    library.record_usage(rt.ctx, lid, production_id=rt.pid, project_id=rt.project_id, scene=scene)
    return _resolved(lib, rt, provider_note="recreación generada (IA)")




def generate_video(rt: Runtime, shot: dict, scene: int, task_id: str, first_frame: dict) -> dict | None:
    from .. import budget as bmod
    gen = rt.providers.generators.get("video")
    if not gen:
        return None
    if not bmod.get_settings(rt.ctx, rt.owner)["allow_video_generation"]:
        rt.note("budget", "Vídeo IA desactivado en los ajustes de presupuesto", scene)
        return None
    prompt = shot.get("generation_prompt") or shot.get("description", "")
    qv = rt.semantic(prompt, agent="generator")
    hits = library.search(rt.ctx, rt.owner, prompt, kinds=["video"], project_id=rt.project_id, exclude=_used_in_production(rt),
                          limit=1, min_score=0.55 if qv is not None else 0.5, query_vec=qv)
    if hits:   # equivalent footage already in the library: never pay to regenerate
        h = hits[0]
        library.record_usage(rt.ctx, h["id"], production_id=rt.pid, project_id=rt.project_id, scene=scene, reused=True)
        if h["acquisition_cost_usd"]:
            rt.set_state(f"savings.v{scene}_{h['id'][-6:]}", h["acquisition_cost_usd"])
        return _resolved(h, rt, provider_note="vídeo reutilizado de la biblioteca")
    secs = 5
    price = secs * costs.prices()["video_gen_per_second"]
    rid, why = rt.reserve("generator", gen.name, price)
    if not rid:
        rt.note("budget", f"Generación de vídeo omitida: {why}", scene)
        return None
    out = Path(tempfile.mkdtemp(dir=rt.workdir("generated"))) / f"genv_s{scene}.mp4"
    cam = {"push_in": "slow dolly in", "pull_out": "slow dolly out", "pan_left": "slow pan left", "pan_right": "slow pan right",
           "tilt_up": "slow tilt up"}.get(shot.get("camera"), "subtle handheld drift")
    try:
        gen.generate(f"{prompt}. Cinematic camera: {cam}. Realistic historical film, natural motion, no text.", Path(first_frame["path"]),
                     out, seconds=secs)
    except Exception as e:  # noqa: BLE001
        bmod.release(rt.ctx, rid)
        rt.note("provider", f"Generación de vídeo fallida: {e}", scene)
        return None
    rt.charge("generator", gen.name, "video_gen", price, scene=scene, task_id=task_id, reservation=rid,
              model=getattr(gen, "model", ""))
    rt.event("video_generated", f"Vídeo IA generado · escena {scene}", scene=scene, agent="generator")
    lid, _ = library.add_to_library(rt.ctx, rt.owner, out, kind="video", provider=gen.name, license="generated",
                                    tags=["recreación", "generated video", *(shot.get("search_query") or "").split()],
                                    description=prompt, era=shot.get("era"), location=shot.get("location"), acquisition_cost_usd=price)
    lib = rt.ctx.db.one("SELECT * FROM library_assets WHERE id=?", (lid,))
    library.record_usage(rt.ctx, lid, production_id=rt.pid, project_id=rt.project_id, scene=scene)
    return _resolved(lib, rt, provider_note=f"vídeo generado (Runway {getattr(gen, 'model', '')})")


def _base_map(rt: Runtime) -> tuple[Path | None, list[float] | None]:
    hits = library.search(rt.ctx, rt.owner, "equirectangular world map", kinds=["map"], limit=1, min_score=0.2)
    if hits:
        try:
            ext = loads(hits[0]["description"]).get("extent")
        except Exception:  # noqa: BLE001
            ext = [-180, -90, 180, 90]
        return library.local_path(rt.ctx, hits[0]["id"]), ext
    src = next((s for s in rt.providers.sources if s.name == "wikimedia"), None)
    if not src:
        return None, None
    try:
        cands = [c for c in src.search("equirectangular projection world map relief", "image", limit=8)
                 if "equirectangular" in c.title.lower() and (c.width or 0) >= 4000 and c.width and c.height
                 and abs(c.width / c.height - 2) < 0.05]
        if not cands:
            return None, None
        c = cands[0]
        tmp = Path(tempfile.mkdtemp(dir=rt.workdir("downloads")))
        p = src.download(c, tmp / "basemap.jpg")
        lid, _ = library.add_to_library(rt.ctx, rt.owner, p, kind="map", provider="wikimedia", license=c.license,
                                        source_url=c.page_url, license_url=c.license_url, attribution=c.attribution,
                                        requires_attribution=c.requires_attribution, tags="equirectangular world map base",
                                        description=dumps({"extent": [-180, -90, 180, 90], "title": c.title}))
        lib = rt.ctx.db.one("SELECT * FROM library_assets WHERE id=?", (lid,))
        _record_license(rt, lib)
        return library.local_path(rt.ctx, lid), [-180, -90, 180, 90]
    except Exception as e:  # noqa: BLE001
        rt.note("provider", f"Mapa base no disponible ({type(e).__name__})")
        return None, None


def animate(rt: Runtime, shot: dict, scene: int, k: int, seconds: float, plate: str | None = None) -> dict:
    from ..media.locks import heavy_slot
    with heavy_slot(rt.ctx.settings.data_dir):
        r = _animate(rt, shot, scene, k, seconds, plate)
    rt.event("animation_done", f"Animación {shot['visual_type']} · escena {scene}", scene=scene, agent="animator")
    return r


def _animate(rt: Runtime, shot: dict, scene: int, k: int, seconds: float, plate: str | None = None) -> dict:
    W, H, fps = _size(rt)
    out = rt.workdir("motion") / f"s{scene:03d}_{k}.mp4"
    vt = shot["visual_type"]
    seconds = max(2.5, seconds)
    note = "animación propia"
    if vt == "map":
        base, ext = _base_map(rt)
        _, real = motion.map_animation(out, spec=shot.get("map") or {}, seconds=seconds, w=W, h=H, fps=fps, base_map=base,
                                       base_extent=ext, seed=scene, ffmpeg_bin=rt.ctx.settings.ffmpeg_bin)
        if not real:
            rt.note("downgrade", "Mapa esquemático (sin mapa base equirectangular en la biblioteca)", scene)
            note = "mapa esquemático"
    elif vt == "timeline":
        tl = shot.get("timeline") or {}
        events = tl.get("events") or rt.task_output("research").get("timeline", [])[:5]
        motion.timeline(out, events=events[:6], seconds=seconds, w=W, h=H, fps=fps, title=tl.get("title", ""), seed=scene,
                        ffmpeg_bin=rt.ctx.settings.ffmpeg_bin)
    elif vt == "title":
        t = shot.get("title") or {}
        motion.title_card(out, title=t.get("title") or rt.spec["director"]["title"], subtitle=t.get("subtitle", ""),
                          seconds=seconds, w=W, h=H, fps=fps, plate=Path(plate) if plate else None, seed=scene,
                          ffmpeg_bin=rt.ctx.settings.ffmpeg_bin)
    else:  # quote / text_reveal / fallback
        qd = shot.get("quote") or {}
        text = qd.get("text") or shot.get("overlay_text") or shot.get("description", "")[:140]
        motion.text_reveal(out, text=text, attribution=qd.get("attribution", ""), seconds=seconds, w=W, h=H, fps=fps,
                           plate=Path(plate) if plate else None, seed=scene, ffmpeg_bin=rt.ctx.settings.ffmpeg_bin)
    key = f"productions/{rt.pid}/motion/{out.name}"
    rt.ctx.storage.put_file(key, out)
    return {"type": "motion", "path": str(rt.ctx.storage.local_path(key)), "provider": "motion_engine", "license": "internal",
            "width": W, "height": H, "note": note, "src_duration": round(seconds, 3)}


def _size(rt: Runtime) -> tuple[int, int, int]:
    from ..timeline import ASPECT_RESOLUTIONS
    s = rt.settings
    W, H = ASPECT_RESOLUTIONS[s.get("aspect", "16:9")][s.get("resolution", "4k")]
    return W, H, int(s.get("fps", 24))


MOTION_TYPES = {"map", "timeline", "title", "quote", "text_reveal"}


def assets(rt: Runtime, task: dict, hb) -> dict:
    n = task["scene"]
    sc = scene_data(rt, n)
    exclude = set(task.get("input", {}).get("exclude", []))
    est_dur = seg.LEAD_IN + _words(sc["narration"]) / (WPM_ES / 60) + seg.TAIL
    wsum = sum(float(s.get("weight", 1)) for s in sc["shots"]) or 1
    out, first_image = [], None
    for k, sh in enumerate(sc["shots"]):
        hb(0.05 + 0.9 * k / max(1, len(sc["shots"])), f"plano {k + 1}/{len(sc['shots'])}: {sh['visual_type']}")
        need = est_dur * float(sh.get("weight", 1)) / wsum
        vt = sh["visual_type"]
        r = None
        if vt in MOTION_TYPES:
            r = animate(rt, sh, n, k, need, plate=first_image)
        elif vt in ("stock_video", "stock_image", "archive_image"):
            r = find_media(rt, sh, vt, n, need, exclude)
            if r is None and vt == "stock_video":
                r = find_media(rt, sh, "archive_image", n, need, exclude)
            if r is None:
                r = generate_image(rt, sh, n, task["id"])
                if r:
                    rt.note("fallback", f"Plano {k + 1}: sin material real adecuado; se usó una recreación generada", n)
        elif vt == "render_3d":
            r = blender_shot(rt, sh, n, k, need, task["id"], hb)
            if r is None:
                r = generate_image(rt, sh, n, task["id"])
        elif vt == "generated_video" and sh.get("blender_equivalent") and blender_available():
            r = blender_shot(rt, sh, n, k, need, task["id"], hb)      # equivalent quality at a fraction of Runway's cost
            if r is None:
                r = generate_image(rt, sh, n, task["id"])
                if r:
                    v = generate_video(rt, sh, n, task["id"], r)
                    r = v or r
        elif vt in ("generated_image", "generated_video"):
            r = generate_image(rt, sh, n, task["id"])
            if r and vt == "generated_video":
                v = generate_video(rt, sh, n, task["id"], r)
                if v:
                    r = v
                else:
                    rt.note("downgrade", f"Plano {k + 1}: vídeo IA no disponible; imagen generada con movimiento de cámara", n)
            if r is None:
                r = find_media(rt, sh, "archive_image", n, need, exclude) or find_media(rt, sh, "stock_video", n, need, exclude)
        if r is None:
            r = animate(rt, {**sh, "visual_type": "text_reveal"}, n, k, need + 1.0, plate=first_image)
            rt.note("downgrade", f"Plano {k + 1} ('{sh.get('description', '')[:60]}'): sin recurso disponible; tarjeta tipográfica", n)
        if r["type"] == "image" and not first_image:
            first_image = r["path"]
        if r["type"] == "video":
            try:
                r["has_audio"] = probe_mod.probe(Path(r["path"]), rt.ctx.settings.ffprobe_bin).has_audio
            except Exception:  # noqa: BLE001
                r["has_audio"] = False
        r["thumb"] = _shot_thumb(rt, r, n, k)
        if r.get("provider") not in (None, "motion_engine"):
            rt.event("resource_found", f"Escena {n} · plano {k + 1}: {r.get('note') or r.get('provider')}", scene=n, agent="assets",
                     thumb=r["thumb"])
        out.append({**r, "camera": sh.get("camera", "drift"), "weight": float(sh.get("weight", 1)),
                    "speed": float(sh.get("speed", 1)), "overlay_text": sh.get("overlay_text", ""),
                    "visual_type": vt, "description": sh.get("description", "")})
    rt.event("scene_assets_ready", f"Escena {n}: recursos listos ({len(out)} planos)", scene=n, agent="assets")
    return {"shots": out}


def blender_available() -> bool:
    from ..media.blender import engine
    return engine.available()


def blender_shot(rt: Runtime, sh: dict, n: int, k: int, seconds: float, task_id: str, hb) -> dict | None:
    from ..media.blender import engine, spec as bspec
    from . import animator3d
    if not engine.available():
        rt.note("blender", f"Plano 3D de la escena {n}: Blender no está instalado en este worker", n)
        return None
    brief = sh.get("scene_3d") or sh.get("generation_prompt") or sh.get("description", "")
    try:
        r = animator3d.render_shot(rt, brief, scene=n, k=k, seconds=max(2.5, seconds), task_id=task_id,
                                   hb=lambda p, st: hb(None, st))
        rt.event("animation_done", f"Render 3D Blender · escena {n}", scene=n, agent="animator")
        return r
    except (engine.BlenderError, bspec.SpecError) as e:
        rt.note("blender", f"Render 3D de la escena {n} no realizado: {str(e)[:240]}", n)
        return None


def _shot_thumb(rt: Runtime, r: dict, n: int, k: int) -> str | None:
    """Small JPEG for the live filmstrip (one per shot; no per-frame storage)."""
    key = f"productions/{rt.pid}/thumbs/s{n:03d}_{k}.jpg"
    dst = rt.ctx.storage.local_path(key)
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        if r["type"] == "image":
            from PIL import Image
            with Image.open(r["path"]) as im:
                im = im.convert("RGB")
                im.thumbnail((480, 480))
                im.save(dst, "JPEG", quality=78)
        else:
            subprocess.run([rt.ctx.settings.ffmpeg_bin, "-loglevel", "error", "-y", "-ss", "0.6", "-i", r["path"], "-frames:v", "1",
                            "-vf", "scale=480:-2", "-q:v", "5", str(dst)], timeout=60, check=True)
        return key
    except Exception:  # noqa: BLE001
        return None


# ============================================================ 09 Music & sound
def sound(rt: Runtime, task: dict, hb) -> dict:
    scenes = all_scenes(rt)
    groups, cur = [], None
    for s in scenes:
        mood = (s.get("music") or {}).get("mood", "epic")
        if cur and cur["mood"] == mood:
            cur["scenes"].append(s["scene"])
            cur["intensity"] = max(cur["intensity"], float(s["music"].get("intensity", 0.5)))
        else:
            cur = {"mood": mood, "scenes": [s["scene"]], "intensity": float((s.get("music") or {}).get("intensity", 0.5))}
            groups.append(cur)
    style = rt.spec["director"]["style_bible"].get("music_style", "")
    est_total = sum(seg.LEAD_IN + _words(s["narration"]) / (WPM_ES / 60) + seg.TAIL for s in scenes)
    tracks, procedural = [], 0
    used: set[str] = set()
    for gi, g in enumerate(groups):
        hb(0.1 + 0.8 * gi / max(1, len(groups)), f"música: {g['mood']}")
        if g["mood"] == "silence":
            tracks.append({**g, "path": None, "silence": True})
            continue
        q = f"{g['mood']} {style} instrumental cinematic"
        hits = library.search(rt.ctx, rt.owner, q, kinds=["music"], project_id=rt.project_id, exclude=used, limit=1, min_score=0.15)
        lib = hits[0] if hits else None
        if not lib:
            for src in rt.providers.sources:
                if "music" not in src.kinds:
                    continue
                try:
                    cands = [c for c in src.search(q, "music", limit=4) if c.commercial_ok]
                except Exception as e:  # noqa: BLE001
                    rt.note("provider", f"{src.name}: búsqueda de música fallida ({type(e).__name__})")
                    continue
                if not cands:
                    continue
                c = cands[0]
                tmp = Path(tempfile.mkdtemp(dir=rt.workdir("downloads")))
                try:
                    p = src.download(c, tmp / f"music_{c.provider_asset_id}{Path(c.download_url).suffix[:5]}")
                    lid, _ = library.add_to_library(rt.ctx, rt.owner, p, kind="music", provider=src.name, license=c.license,
                                                    source_url=c.page_url, license_url=c.license_url, attribution=c.attribution,
                                                    requires_attribution=c.requires_attribution, tags=[g["mood"], style, *c.tags],
                                                    description=c.title)
                    lib = rt.ctx.db.one("SELECT * FROM library_assets WHERE id=?", (lid,))
                    break
                except Exception as e:  # noqa: BLE001
                    rt.note("provider", f"{src.name}: descarga de música fallida ({type(e).__name__})")
                finally:
                    shutil.rmtree(tmp, ignore_errors=True)
        if lib:
            used.add(lib["id"])
            library.record_usage(rt.ctx, lib["id"], production_id=rt.pid, project_id=rt.project_id, scene=g["scenes"][0],
                                 reused=bool(hits))
            _record_license(rt, lib)
            tracks.append({**g, "path": str(library.local_path(rt.ctx, lib["id"])), "library_id": lib["id"], "procedural": False})
        else:
            secs = sum(seg.LEAD_IN + _words(s["narration"]) / (WPM_ES / 60) + seg.TAIL for s in scenes if s["scene"] in g["scenes"]) + 6
            out = rt.workdir("music") / f"pad_{gi}_{g['mood']}.wav"
            moods = {"epic": "epic", "tension": "tension", "melancholy": "melancholy", "mystery": "mystery", "wonder": "wonder"}
            procedural_pad(out, min(secs, est_total + 10), moods.get(g["mood"], "calm"), seed=gi)
            procedural += 1
            tracks.append({**g, "path": str(out), "procedural": True})
    if procedural:
        rt.note("downgrade", f"{procedural} cue(s) musicales con pad procedural de calidad básica (sin música licenciada en "
                             "biblioteca ni proveedores). Importa música a la biblioteca para mejorar el resultado.")
    sfx = []
    for s in scenes:
        for tag in (s.get("sfx") or [])[:2]:
            hits = library.search(rt.ctx, rt.owner, tag, kinds=["sfx"], project_id=rt.project_id, limit=1, min_score=0.25)
            if hits:
                sfx.append({"scene": s["scene"], "tag": tag, "path": str(library.local_path(rt.ctx, hits[0]["id"])),
                            "library_id": hits[0]["id"]})
    wanted = sum(len(s.get("sfx") or []) for s in scenes)
    if wanted and not sfx:
        rt.note("sound", "Efectos sonoros solicitados pero no hay SFX en la biblioteca; impórtalos para usarlos.")
    return {"tracks": tracks, "sfx": sfx}


# ============================================================ 10 Editor (scene segment) + 12 QC (technical)
def _scene_plan(rt: Runtime, sc: dict, visuals: dict, narr: dict) -> seg.ScenePlan:
    shots = [seg.Shot(type=v["type"], path=v["path"], camera=v.get("camera", "drift"), in_s=float(v.get("in_s") or 0),
                      src_duration=v.get("src_duration"), speed=float(v.get("speed", 1)), has_audio=bool(v.get("has_audio")),
                      width=v.get("width"), height=v.get("height"), overlay_text=v.get("overlay_text", ""),
                      weight=float(v.get("weight", 1)), label=v.get("description", "")) for v in visuals["shots"]]
    return seg.ScenePlan(index=sc["scene"], shots=shots, narration_path=str(rt.ctx.storage.local_path(narr["key"])),
                         narration_duration=float(narr["duration"] or 0), words=narr.get("words"), grade=sc.get("grade", "neutral"),
                         fade_in_black=bool(sc.get("fade_in_black")), fade_out_black=bool(sc.get("fade_out_black")))


def editor(rt: Runtime, task: dict, hb) -> dict:
    n = task["scene"]
    sc = scene_data(rt, n)
    W, H, fps = _size(rt)
    for attempt in range(3):
        visuals = rt.task_output(f"scene:{n}:visuals")
        narr = rt.task_output(f"scene:{n}:narration")
        plan = _scene_plan(rt, sc, visuals, narr)
        key = seg.content_hash({"shots": [s.__dict__ for s in plan.shots], "narr": narr["key"], "dur": plan.narration_duration,
                                "grade": plan.grade, "size": [W, H, fps], "fi": plan.fade_in_black, "fo": plan.fade_out_black})
        out = rt.workdir("segments") / f"scene_{n:03d}_{key}.mp4"
        if not out.exists():
            from ..media.locks import heavy_slot
            with heavy_slot(rt.ctx.settings.data_dir, on_wait=lambda: hb(None, "esperando turno de render (servidor ocupado)")):
                hb(0.1 + attempt * 0.3, f"renderizando escena {n} ({W}x{H})")
                seg.render_scene(plan, out, rt.workdir("segwork", f"s{n}_{key}"), W=W, H=H, fps=fps,
                                 ffmpeg_bin=rt.ctx.settings.ffmpeg_bin, font_file=motion.font_path(motion.SERIF))
        else:
            hb(0.5, "segmento en caché")
        hb(0.8, "control de calidad del segmento")
        rep = qc_mod.run_qc(out, {"width": W, "height": H, "fps": fps, "duration": plan.duration},
                            ffmpeg_bin=rt.ctx.settings.ffmpeg_bin, ffprobe_bin=rt.ctx.settings.ffprobe_bin)
        blacks = [b for b in rep["measured"]["black_segments"]
                  if not (plan.fade_in_black and b["start"] < 1.0) and not (plan.fade_out_black and b["end"] > plan.duration - 1.0)]
        problems = [f for f in rep["findings"] if f["code"] in ("resolution", "decode", "fps")]
        dup = _duplicate_check(rt, n, out, plan.duration) if attempt == 0 else None
        if not blacks and not problems and not dup:
            prev = _previews(rt, n, out, plan.duration, key)
            rt.event("qc_done", f"Escena {n}: control de calidad superado", scene=n, agent="qc")
            return {"path": str(out), "duration": plan.duration, "cache_key": key, "qc": rep, "attempts": attempt + 1, "previews": prev}
        if attempt == 2:
            rt.note("qc", f"Escena {n}: incidencias persistentes tras correcciones: {[b for b in blacks] or problems or dup}", n)
            return {"path": str(out), "duration": plan.duration, "cache_key": key, "qc": rep, "attempts": 3, "unresolved": True,
                    "previews": _previews(rt, n, out, plan.duration, key)}
        # targeted fix: re-resolve visuals for this scene only, excluding the assets that caused the issue
        bad = {s.get("library_id") for s in visuals["shots"] if s.get("library_id")} if (blacks or dup) else set()
        rt.note("qc", f"Escena {n}: {'negros' if blacks else 'repetición visual' if dup else 'formato'} detectado; se sustituyen recursos", n)
        new_vis = assets(rt, {**task, "input": {"exclude": list(bad)}}, lambda *a: None)
        rt.ctx.db.execute("UPDATE production_tasks SET output_json=? WHERE production_id=? AND key=?",
                          (dumps(new_vis), rt.pid, f"scene:{n}:visuals"))
    raise AgentError("no alcanzable")


def _previews(rt: Runtime, n: int, seg_path: Path, duration: float, key: str) -> dict | None:
    rel = f"productions/{rt.pid}/previews/s{n:03d}_{key}"
    outdir = rt.ctx.storage.local_path(rel + "/x").parent
    try:
        meta = seg.make_previews(seg_path, outdir, duration=duration, ffmpeg_bin=rt.ctx.settings.ffmpeg_bin)
    except Exception as e:  # noqa: BLE001
        rt.note("preview", f"Previsualización no disponible ({type(e).__name__})", n)
        return None
    prev = {"dir": rel, **meta, "duration": duration}
    rt.event("segment_rendered", f"Escena {n} renderizada · previsualización disponible", scene=n, agent="editor", preview=rel)
    return prev


def _frame_hashes(path: Path, duration: float, ffmpeg_bin: str) -> list[str]:
    """dHash of 3 frames (25/50/75%), skipping near-uniform frames that carry no identity."""
    import numpy as np
    from PIL import Image
    out = []
    with tempfile.TemporaryDirectory() as td:
        for k, f in enumerate((0.25, 0.5, 0.75)):
            fr = Path(td) / f"{k}.png"
            r = subprocess.run([ffmpeg_bin, "-loglevel", "error", "-y", "-ss", f"{duration * f:.2f}", "-i", str(path), "-frames:v", "1",
                                "-vf", "scale=96:-2", str(fr)], capture_output=True)
            if r.returncode or not fr.exists():
                continue
            with Image.open(fr) as im:
                if float(np.asarray(im.convert("L")).std()) < 18:
                    continue
                hsh = library.dhash_image(im)
                if hsh:
                    out.append(hsh)
    return out


def _duplicate_check(rt: Runtime, n: int, path: Path, duration: float) -> str | None:
    hs = _frame_hashes(path, duration, rt.ctx.settings.ffmpeg_bin)
    if len(hs) < 2:
        return None
    st = rt.state().get("segment_hashes", {})
    for other, oh in st.items():
        if other == str(n) or not isinstance(oh, list):
            continue
        close = sum(1 for a in hs for b in oh if library.hamming(a, b) <= 2)
        if close >= len(hs):          # every sampled frame matches another scene → repeated footage
            return f"muy similar a la escena {other}"
    rt.set_state(f"segment_hashes.{n}", hs)
    return None


# ============================================================ Assembly + delivery
def _music_cues(tracks: list[dict], scenes: list[dict], offsets: list[float], durations: list[float]) -> list[dict]:
    pos = {s["scene"]: i for i, s in enumerate(scenes)}
    cues = []
    for t in tracks:
        if t.get("silence") or not t.get("path"):
            continue
        idx = [pos[s] for s in t["scenes"] if s in pos]
        if not idx:
            continue
        start = offsets[min(idx)]
        end = offsets[max(idx)] + durations[max(idx)] + 1.5
        cues.append({"path": t["path"], "start": max(0.0, start - (1.0 if start > 0 else 0)), "end": end,
                     "volume": round(0.35 + 0.4 * float(t.get("intensity", 0.5)), 3), "in_s": 0})
    return cues


def assemble(rt: Runtime, task: dict, hb) -> dict:
    scenes = all_scenes(rt)
    W, H, fps = _size(rt)
    segs = []
    for s in scenes:
        r = rt.task_output(f"scene:{s['scene']}:render")
        nr = rt.task_output(f"scene:{s['scene']}:narration")
        segs.append({"path": r["path"], "duration": r["duration"], "narration_path": str(rt.ctx.storage.local_path(nr["key"])),
                     "words": nr.get("words"), "transition_out": s.get("transition_out", "dissolve"), "j_cut": s.get("j_cut")})
    offsets, t_end = [0.0], segs[0]["duration"]
    for k in range(1, len(segs)):
        _, td = seg.TRANSITIONS.get(segs[k - 1]["transition_out"], seg.TRANSITIONS["dissolve"])
        td = min(td, segs[k - 1]["duration"] / 3, segs[k]["duration"] / 3)
        offsets.append(t_end - td)
        t_end = offsets[-1] + segs[k]["duration"]
    snd = rt.task_output("music")
    music = _music_cues(snd.get("tracks", []), scenes, offsets, [s["duration"] for s in segs])
    pos = {s["scene"]: i for i, s in enumerate(scenes)}
    sfx = [{"path": x["path"], "at": offsets[pos[x["scene"]]] + 0.2, "volume": 0.45} for x in snd.get("sfx", []) if x["scene"] in pos]
    hb(0.1, f"montaje final: {len(segs)} escenas, {t_end / 60:.1f} min")
    work = rt.workdir("assembly", task["id"][-8:] + f"_{task.get('attempts', 0)}")
    from ..media.locks import heavy_slot
    rt.event("assembly_started", f"Montaje final: {len(segs)} escenas", agent="editor")
    with heavy_slot(rt.ctx.settings.data_dir, on_wait=lambda: hb(None, "esperando turno de render")):
      res = seg.assemble(segs, work / "master.mp4", work, W=W, H=H, fps=fps, music=music, sfx=sfx,
                       burn_subtitles=rt.settings.get("burn_subtitles", False), quality_crf=rt.settings.get("quality_crf", 17),
                       ffmpeg_bin=rt.ctx.settings.ffmpeg_bin, encoder=os.environ.get("DV_RENDER_ENCODER", "x264"))
    est = costs.estimate_render(res["duration"], rt.settings.get("resolution", "4k"), fps)
    rt.charge("editor", "render_cpu", "render", est["render_cpu"] * 2, task_id=task["id"])
    return {**res, "offsets": offsets, "scene_order": [s["scene"] for s in scenes]}


def delivery(rt: Runtime, task: dict, hb) -> dict:
    a = rt.task_output("assemble")
    W, H, fps = _size(rt)
    master = Path(a["path"])
    hb(0.1, "control de calidad final")
    rep = qc_mod.run_qc(master, {"width": W, "height": H, "fps": fps, "duration": a["duration"]},
                        ffmpeg_bin=rt.ctx.settings.ffmpeg_bin, ffprobe_bin=rt.ctx.settings.ffprobe_bin,
                        platform="youtube")
    # intentional darkness: opening fade + dark title card, closing fade
    scenes0 = all_scenes(rt)
    intro_end = 1.2
    if scenes0 and scenes0[0]["shots"] and scenes0[0]["shots"][0]["visual_type"] in MOTION_TYPES and len(a["offsets"]) > 1:
        intro_end = a["offsets"][1] + 0.5
    kept, intentional = [], []
    for f in rep["findings"]:
        if f["code"] == "black_frames":
            m = re.search(r"([\d.]+)s–([\d.]+)s", f["message"])
            if m and (float(m.group(1)) < 0.1 and float(m.group(2)) <= intro_end or float(m.group(2)) >= a["duration"] - 1.3):
                intentional.append(f["message"])
                continue
        kept.append(f)
    if intentional:
        rep["score"] = min(100, rep["score"] + 5 * len(intentional))
        rep["findings"] = kept
        rep["measured"]["intentional_black"] = intentional
    st = rt.state()
    if st.get("fix_loops", 0) < 1:
        bad_scenes = set()
        offs, order = a["offsets"], a["scene_order"]
        for b in rep["measured"]["black_segments"]:
            if b["start"] < 1.2 or b["end"] > a["duration"] - 1.2:
                continue
            for i, o in enumerate(offs):
                end = offs[i + 1] if i + 1 < len(offs) else a["duration"]
                if o <= b["start"] < end:
                    bad_scenes.add(order[i])
        if bad_scenes:
            from .orchestrator import reopen_scenes
            rt.set_state("fix_loops", st.get("fix_loops", 0) + 1)
            rt.note("qc", f"QC final: negros en escenas {sorted(bad_scenes)}; se rehacen solo esos fragmentos")
            reopen_scenes(rt, sorted(bad_scenes))
            return {"requeued": sorted(bad_scenes)}
    scenes = all_scenes(rt)
    chapters, seen = [], set()
    for s, o in zip(scenes, a["offsets"]):
        if s["seq"] not in seen:
            seen.add(s["seq"])
            chapters.append({"t": round(o if chapters else 0.0, 1), "title": s["seq_title"]})
    credits = rt.ctx.db.all("SELECT DISTINCT provider, license_type, attribution, source_url FROM asset_licenses "
                            "WHERE project_id=? AND notes LIKE ?", (rt.project_id, f"%{rt.pid}%"))
    hb(0.4, "metadatos")
    meta = rt.llm("director", system=prompts.METADATA, tool="youtube_metadata", schema=schemas.METADATA, task_id=task["id"],
                  prompt={"produccion": rt.spec["director"], "capitulos": chapters,
                          "resumen": rt.task_output("research").get("summary", ""),
                          "estrategia_mercado": market_brief(rt, "metadata")}, max_tokens=6000)
    fmt = lambda t: f"{int(t // 60)}:{int(t % 60):02d}"  # noqa: E731
    desc = meta["description"].rstrip() + "\n\nCapítulos\n" + "\n".join(f"{fmt(c['t'])} {c['title']}" for c in chapters)
    attributions = [c for c in credits if c["attribution"]]
    if attributions:
        desc += "\n\nCréditos y licencias\n" + "\n".join(f"- {c['attribution']} ({c['license_type']}) {c['source_url'] or ''}".rstrip()
                                                        for c in attributions)
    hb(0.6, "miniatura")
    work = rt.workdir("delivery")
    first_img = next((v["path"] for s in scenes for v in rt.task_output(f"scene:{s['scene']}:visuals").get("shots", [])
                      if v["type"] == "image"), None)
    gen = rt.providers.generators.get("image")
    if gen:
        price, quality = _image_price(rt)
        rid, _ = rt.reserve("delivery", gen.name, price)
        if rid:
            try:
                plate = work / "thumb_plate.png"
                sb = rt.spec["director"]["style_bible"]
                gen.generate(f"Miniatura de YouTube para un documental: {meta['title']}. {sb.get('visual_style', '')}. Imagen "
                             "cinematográfica impactante y veraz, un sujeto claro, alto contraste, espacio negativo a la izquierda "
                             "para el título, sin texto.", plate, quality=quality)
                rt.charge("delivery", gen.name, "thumbnail", price, task_id=task["id"], reservation=rid)
                first_img = str(plate)
            except Exception as e:  # noqa: BLE001
                from .. import budget
                budget.release(rt.ctx, rid)
                rt.note("provider", f"Miniatura generada no disponible ({type(e).__name__}); se usa un fotograma")
    tc = work / "thumb.mp4"
    motion.title_card(tc, title=meta.get("thumbnail_text") or meta["title"][:30], subtitle="", seconds=2.2, w=1280, h=720, fps=10,
                      plate=Path(first_img) if first_img else None, ffmpeg_bin=rt.ctx.settings.ffmpeg_bin)
    thumb = work / "thumbnail.jpg"
    subprocess.run([rt.ctx.settings.ffmpeg_bin, "-loglevel", "error", "-y", "-ss", "1.6", "-i", str(tc), "-frames:v", "1",
                    "-q:v", "2", str(thumb)], check=True)
    from .. import services as svc
    base = re.sub(r"[^\w]+", "_", meta["title"].lower())[:50].strip("_") or "documental"
    mid = svc.register_file_asset(rt.ctx, rt.project_id, master, f"{base}.mp4", origin="render", kind="video")
    info = probe_mod.probe(master, rt.ctx.settings.ffprobe_bin)
    rt.ctx.db.update("assets", mid, {"duration_s": info.duration_s, "width": info.width, "height": info.height, "fps": info.fps,
                                     "has_audio": int(info.has_audio), "mime": "video/mp4",
                                     "quality_class": probe_mod.quality_class(info.width, info.height)})
    files = {"video": mid}
    for name, src, kind in ((f"{base}.srt", a["srt"], "subtitle"), (f"{base}.vtt", a["vtt"], "subtitle"),
                            (f"{base}_miniatura.jpg", str(thumb), "image")):
        files[name.rsplit(".", 1)[-1]] = svc.register_file_asset(rt.ctx, rt.project_id, Path(src), name, origin="render", kind=kind)
    (work / "metadata.json").write_text(dumps({**meta, "description": desc, "chapters": chapters}), encoding="utf-8")
    files["metadata"] = svc.register_file_asset(rt.ctx, rt.project_id, work / "metadata.json", f"{base}_metadata.json",
                                                origin="render", kind="other")
    quality = quality_report(rt, scenes, rep)
    rt.event("delivered", "Documental entregado", agent="delivery")
    if rt.providers.openai:
        from ..providers.openai_suite import frames_of
        fr = frames_of(master, "video", rt.workdir("qcframes"), n=6, ffmpeg_bin=rt.ctx.settings.ffmpeg_bin, duration=a["duration"])
        va = rt.vision(fr, "calidad visual cinematográfica de un documental histórico", agent="qc")
        if va:
            quality["visual_review"] = {"quality": va["quality"], "ai_artifacts": va["ai_artifacts"], "watermark": va["watermark"],
                                        "burned_text": va["burned_text"], "description": va["description"]}
    rt.ctx.db.execute("UPDATE productions SET output_asset_id=?, quality_json=?, updated_at=? WHERE id=?",
                      (mid, dumps(quality), now_iso(), rt.pid))
    return {"files": files, "metadata": {**meta, "description": desc, "chapters": chapters}, "qc": rep, "quality": quality}


def quality_report(rt: Runtime, scenes: list[dict], final_qc: dict) -> dict:
    W, H, _ = _size(rt)
    out_short = min(W, H)
    total, native, by_provider, upscaled = 0, 0, {}, []
    for s in scenes:
        for v in rt.task_output(f"scene:{s['scene']}:visuals").get("shots", []):
            total += 1
            by_provider[v.get("provider", "?")] = by_provider.get(v.get("provider", "?"), 0) + 1
            short = min(v.get("width") or 0, v.get("height") or 0)
            if v["type"] == "motion" or short >= out_short:
                native += 1
            else:
                upscaled.append({"scene": s["scene"], "provider": v.get("provider"), "source": f"{v.get('width')}x{v.get('height')}"})
    st = rt.state()
    narr = [rt.task_output(f"scene:{s['scene']}:narration").get("timing_source") for s in scenes]
    return {
        "output": f"{W}x{H}", "shots": total, "native_shots": native,
        "native_ratio": round(native / max(1, total), 3), "upscaled": upscaled[:50],
        "label": ("Resolución nativa en todos los planos" if not upscaled else
                  f"Salida {W}x{H}; {len(upscaled)} de {total} planos reescalados desde menor resolución (no nativos)"),
        "providers": by_provider, "subtitle_timing": {k: narr.count(k) for k in set(narr)},
        "notes": st.get("notes", []), "savings_usd": round(sum((st.get("savings") or {}).values()), 4),
        "final_qc": {"score": final_qc["score"], "passed": final_qc["passed"], "findings": final_qc["findings"],
                     "lufs": final_qc["measured"]["integrated_lufs"]},
    }
