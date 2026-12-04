"""Production blueprint: the 20-section plan shown to the user before execution.

Every section carries an explicit status so the UI never presents planned
capabilities as done:
  ready         - filled and executable now
  needs_llm     - requires the Claude planner (ANTHROPIC_API_KEY not set)
  needs_input   - user must supply something (footage, script, voice track)
  planned:<n>   - capability scheduled for roadmap phase n, not executable yet
"""
from __future__ import annotations

import re

from .costs import estimate_production

SECTIONS = ["script", "hook", "narrative_structure", "storyboard", "timeline", "required_footage", "stock_searches",
            "generated_images", "generated_animations", "voice_over", "music", "sound_effects", "subtitle_plan",
            "transitions", "color_grading", "thumbnail", "platform_versions", "metadata", "estimated_cost",
            "estimated_time"]

PLATFORM_ASPECT = {"tiktok": "9:16", "youtube_shorts": "9:16", "instagram_reels": "9:16", "snapchat": "9:16",
                   "youtube": "16:9", "facebook": "16:9", "x": "16:9", "linkedin": "1:1"}


def extract_inline_script(command: str) -> str | None:
    m = re.search(r"(?:guion|guión|script|narraci[oó]n|texto)\s*:\s*[\"“«]?(.+?)[\"”»]?\s*$", command, re.I | re.S)
    return m.group(1).strip() if m else None


def _sec(status: str, value=None, note: str = "") -> dict:
    return {"status": status, "value": value, "note": note}


def build_blueprint(req: dict, assets: list[dict], llm_plan: dict | None = None) -> dict:
    duration = float(req.get("duration_s") or 30)
    visual = [a for a in assets if a["kind"] in ("video", "image")]
    audio = [a for a in assets if a["kind"] == "audio"]
    inline_script = extract_inline_script(req["raw"])
    llm = llm_plan or {}
    s: dict[str, dict] = {}

    script = llm.get("script") or inline_script
    s["script"] = _sec("ready", script, "Guion escrito por Claude" if llm.get("script") else "Guion incluido en tu instrucción") \
        if script else _sec("needs_llm", None, "Configura ANTHROPIC_API_KEY o incluye 'guion: ...' en la instrucción")
    s["hook"] = _sec("ready", llm["hook"]) if llm.get("hook") else (
        _sec("ready", script.split(".")[0] + ".", "Primera frase del guion") if script else _sec("needs_llm"))
    s["narrative_structure"] = _sec("ready", llm["narrative_structure"]) if llm.get("narrative_structure") else _sec(
        "ready", ["Gancho", "Desarrollo", "Cierre / CTA"], "Estructura por defecto")

    if llm.get("storyboard"):
        s["storyboard"] = _sec("ready", llm["storyboard"])
    elif visual:
        per = duration / len(visual)
        s["storyboard"] = _sec("ready", [
            {"scene": i + 1, "start_s": round(i * per, 2), "end_s": round((i + 1) * per, 2),
             "visual": a["filename"], "source": "user_footage", "asset_id": a["id"]} for i, a in enumerate(visual)],
            "Reparto uniforme de tu material; la edición automática recorta silencios y ajusta duración")
    else:
        s["storyboard"] = _sec("needs_input", None, "Sube vídeos o imágenes (stock y generación llegan en fases 3–4)")

    _music = [a for a in audio if re.search(r"music|musica|song|track|beat", a["filename"], re.I)]
    _voice = [a for a in audio if a not in _music]
    s["timeline"] = _sec("ready" if visual else "needs_input",
                         {"pistas": ", ".join(["V1 principal"] + (["A1 voz en off"] if _voice else []) +
                                              (["A2 música"] if _music else []) + (["Subtítulos"] if script else [])),
                          "duración": f"{duration:g} s"})
    s["required_footage"] = _sec("ready", [a["filename"] for a in visual]) if visual else _sec("needs_input")
    queries = [sc.get("stock_query") for sc in (llm.get("storyboard") or []) if sc.get("stock_query")]
    s["stock_searches"] = _sec("planned:4", queries or None, "Conector Envato/Pexels: Fase 4. Las búsquedas quedan registradas.")
    s["generated_images"] = _sec("planned:3", None, "Proveedores de imagen IA: Fase 3")
    s["generated_animations"] = _sec("planned:3", None, "Motion graphics y animación: Fase 3")

    voice_assets = [a for a in audio if not re.search(r"music|musica|song|track|beat", a["filename"], re.I)]
    music_assets = [a for a in audio if a not in voice_assets]
    if req.get("narration"):
        if voice_assets:
            s["voice_over"] = _sec("ready", {"pista": voice_assets[0]["filename"]}, "Usará tu pista de voz subida")
        elif script:
            s["voice_over"] = _sec("needs_input", {"language": req.get("language")},
                                   "TTS: requiere OPENAI_API_KEY (proveedor implementado, pendiente de verificación en vivo)")
        else:
            s["voice_over"] = _sec("needs_llm")
    else:
        s["voice_over"] = _sec("ready", None, "Sin narración")
    if req.get("music"):
        s["music"] = _sec("ready", {"pista": music_assets[0]["filename"]}, "Tu pista, con ducking bajo la voz") if music_assets else \
            _sec("needs_input", llm.get("music"), "Sube una pista con licencia (nombre con 'music'); biblioteca licenciada en Fase 2/4")
    else:
        s["music"] = _sec("ready", None, "Sin música")
    s["sound_effects"] = _sec("planned:2", llm.get("sound_effects"))
    s["subtitle_plan"] = _sec("ready", {"estilo": "abajo, respetando zona segura", "sincronía": "proporcional al guion (sin ASR)"}) if (
        req.get("subtitles") and script) else _sec("ready", None, "Sin subtítulos" if not req.get("subtitles") else
                                                    "Sin guion no hay subtítulos (ASR en Fase 2)")
    s["transitions"] = _sec("ready", ["corte seco"], "Transiciones animadas: Fase 2")
    s["color_grading"] = _sec("planned:2", llm.get("color_grade"), "Etalonaje/LUTs: Fase 2")
    s["thumbnail"] = _sec("planned:5", llm.get("thumbnail"))

    platforms = req.get("platforms") or []
    versions = [{"platform": p, "aspect": PLATFORM_ASPECT.get(p, req.get("aspect", "9:16")),
                 "resolution": req.get("resolution", "1080p")} for p in platforms] or \
               [{"platform": "generic", "aspect": req.get("aspect", "9:16"), "resolution": req.get("resolution", "1080p")}]
    s["platform_versions"] = _sec("ready", versions,
                                  "Una versión por relación de aspecto; re-edición específica por plataforma en Fase 6")
    s["metadata"] = _sec("ready", llm["metadata"]) if llm.get("metadata") else _sec("needs_llm")
    cost = estimate_production(req, uses_llm=bool(llm_plan))
    s["estimated_cost"] = _sec("ready", cost)
    n_aspects = len({v["aspect"] for v in versions})
    est_s = 20 + duration * {"720p": 0.6, "1080p": 1.2, "4k": 5.0}.get(req.get("resolution", "1080p"), 1.2) * n_aspects
    s["estimated_time"] = _sec("ready", {"seconds": round(est_s)}, "Estimación con 4 vCPU; depende de la carga de la cola")

    publish = None
    if req.get("publish_requested"):
        publish = {"requested": True, "destinations": platforms, "schedule": req.get("schedule_text"),
                   "status": "planned:5", "note": "La publicación en redes llega en la Fase 5 (OAuth oficial). No se publicará nada ahora."}
    executable = bool(visual)
    blockers = [k for k, v in s.items() if v["status"] in ("needs_input",) and k in ("storyboard", "timeline")]
    return {"request": req, "sections": s, "order": SECTIONS, "publish": publish,
            "executable": executable, "blockers": blockers, "script_text": script}
