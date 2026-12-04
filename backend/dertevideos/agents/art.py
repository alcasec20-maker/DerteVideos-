"""Pre-production: Art Direction → creative approval → Visual Style Bible.

Flow (persisted in productions.state_json["art"] so the app can be closed):
  art_direction task  : Claude analyses the brief and writes 3 project-specific
                        proposals; OpenAI Images renders 2–3 static sketches each
                        (library reuse first, independent pre-production budget).
  art_approval gate   : the orchestrator does not run it until the user approves
                        (explicit approval is the only mandatory creative step).
  visual_bible task   : Claude turns the approved proposal (+ user notes and any
                        reference image) into the Visual Style Bible shared by all
                        agents; it replaces the director's style bible.
"""
from __future__ import annotations

import tempfile
from pathlib import Path

from .. import library
from ..db import dumps, now_iso
from ..providers.llm import compact
from . import workers
from .runtime import Runtime
from .schemas import N, S, SA, obj

STYLES = ["realismo_cinematografico", "animacion_3d", "animacion_2d", "anime", "ilustracion_historica", "motion_graphics",
          "capas_parallax", "estetica_documental", "stop_motion", "reconstruccion_historica", "hibrido"]

ANALYSIS = obj({"tematica": S, "contexto": S, "publico": S, "duracion": S, "estetica": S, "emociones": SA,
                "animacion_recomendada": S, "presupuesto": S, "plataforma": S})
PROPOSAL = obj({
    "id": S, "name": S, "style": {"type": "string", "enum": STYLES}, "logline": S, "why": S,
    "palette": {"type": "array", "items": S}, "lighting": S, "characters": S, "settings": S, "textures": S,
    "camera": S, "animation": S, "color_treatment": S, "composition": S,
    "sketches": {"type": "array", "items": obj({"label": S, "prompt": S})},
})
ART_SCHEMA = obj({"analysis": ANALYSIS, "proposals": {"type": "array", "items": PROPOSAL}})

BIBLE_SCHEMA = obj({
    "style_name": S, "style": {"type": "string", "enum": STYLES}, "summary": S,
    "palette": {"type": "array", "items": obj({"hex": S, "name": S, "use": S})},
    "characters": {"type": "array", "items": obj({"name": S, "look": S, "costume": S})},
    "costume": S, "architecture": S, "lighting": S, "textures": S, "camera_moves": SA, "color_treatment": S,
    "default_grade": {"type": "string", "enum": ["neutral", "warm_epic", "teal_orange", "cold_dramatic", "archive_sepia", "night_blue"]},
    "proportions": S, "animation_type": S, "constraints": SA,
    "master_prompts": obj({"image": S, "video": S, "negative": S}),
    "music_style": S, "narrator_voice": S, "pace": S,
})

ART_SYSTEM = """Eres el director de arte de DerteVideos. Analiza la orden y diseña EXACTAMENTE tres propuestas visuales
claramente diferenciadas entre sí y específicas para ESTE proyecto (nada genérico ni reutilizable para cualquier tema).
Considera temática, contexto, público, duración, emociones, plataforma y presupuesto. Elige estilos adecuados de la lista
(realismo cinematográfico, animación 3D/2D, anime, ilustración histórica, motion graphics, capas/parallax, estética
documental, stop motion, reconstrucción histórica o híbridos). Para cada propuesta: nombre evocador, logline, por qué
encaja, paleta de 5 colores HEX, iluminación, diseño de personajes, escenarios, texturas, cámara, tipo de animación,
tratamiento de color, composición y 2–3 bocetos (label + prompt de imagen detallado en inglés, sin texto en la imagen,
composición 16:9, que muestren estética general, personaje o escenario e iluminación). Si recibes comentarios del usuario
o una imagen de referencia, respétalos con precisión e indica en «why» cómo los aplicas. Responde en español salvo los prompts."""

BIBLE_SYSTEM = """Eres el director de arte de DerteVideos. Convierte la propuesta aprobada (y las notas del usuario, y las
imágenes de referencia si las hay) en la Biblia Visual del proyecto: el documento que seguirán todos los agentes para que
personajes, vestuario, arquitectura, luz, color, cámara y animación sean coherentes en todas las escenas. Prompts maestros
en inglés, concretos y reutilizables: el de imagen se antepondrá a cada generación; el negativo enumera lo que debe
evitarse. Restricciones visuales explícitas y verificables."""


def _art(rt: Runtime) -> dict:
    return rt.state().get("art") or {}


def _set_art(rt: Runtime, art: dict) -> None:
    rt.set_state("art", art)


def _sketch_price(rt: Runtime) -> tuple[float, str]:
    from ..providers.openai_suite import PRICE
    return PRICE["image_medium"], "medium"     # sketches: medium quality is enough to judge a look


def art_direction(rt: Runtime, task: dict, hb) -> dict:
    inp = task.get("input") or {}
    art = _art(rt)
    rnd = int(art.get("round", 0)) + 1
    if art.get("proposals"):
        art.setdefault("history", []).append({"round": art.get("round"), "proposals": art["proposals"],
                                              "feedback": art.get("feedback"), "at": now_iso()})
    art.update({"round": rnd, "status": "generating", "feedback": inp.get("feedback"), "proposals": [],
                "reference": inp.get("reference")})
    _set_art(rt, art)
    rt.event("art_started", f"Dirección artística · ronda {rnd}", agent="art_director")
    d = rt.spec.get("director", {})
    images = []
    if inp.get("reference"):
        try:
            images = [library.local_path(rt.ctx, inp["reference"])]
        except KeyError:
            images = []
    prev = (art.get("history") or [{}])[-1].get("proposals") if inp.get("feedback") else None
    hb(0.1, "analizando la orden y diseñando 3 propuestas")
    out = rt.llm("art_director", system=ART_SYSTEM, tool="art_direction", schema=ART_SCHEMA, task_id=task["id"], images=images,
                 prompt=compact({"orden": rt.prod["command"], "produccion": {k: d.get(k) for k in ("title", "logline", "audience", "duration_s")},
                                 "ajustes": rt.settings, "presupuesto_usd": rt.budget,
                                 "comentarios_usuario": inp.get("feedback"), "combinar_propuestas": inp.get("combine"),
                                 "propuestas_anteriores": prev, "tiene_imagen_referencia": bool(images),
                                 "estrategia_mercado": workers.market_brief(rt, "art")}), max_tokens=9000)
    proposals = out["proposals"][:3]
    for i, p in enumerate(proposals):
        p["id"] = f"r{rnd}p{i + 1}"
        p["images"] = []
    art.update({"analysis": out["analysis"], "proposals": proposals})
    _set_art(rt, art)
    gen = rt.providers.generators.get("image")
    total = sum(len(p["sketches"][:3]) for p in proposals) or 1
    k = 0
    for p in proposals:
        for sk in p["sketches"][:3]:
            k += 1
            hb(0.15 + 0.8 * k / total, f"boceto {k}/{total}: {p['name']}")
            used = {i["library_id"] for q in proposals for i in q["images"] if i.get("library_id")}
            lid = _sketch(rt, p, sk, gen, task["id"], used)
            p["images"].append({"label": sk["label"], "library_id": lid})
            art["proposals"] = proposals
            _set_art(rt, art)
            if lid:
                rt.event("sketch_ready", f"Boceto «{sk['label']}» · {p['name']}", agent="art_director", proposal=p["id"], library_id=lid)
    if not gen:
        rt.note("art", "Sin generador de imágenes: las propuestas se muestran solo con descripción y paleta.")
    art["status"] = "awaiting"
    _set_art(rt, art)
    rt.event("art_ready", "Propuestas visuales listas para tu aprobación", agent="art_director")
    rt.ctx.db.notify(rt.owner, "art_ready", "Elige el estilo visual", "Tres propuestas con bocetos esperan tu aprobación.",
                     link=f"/#/production/{rt.pid}")
    return {"round": rnd, "proposals": [p["id"] for p in proposals]}


def _sketch(rt: Runtime, p: dict, sk: dict, gen, task_id: str, exclude: set[str]) -> str | None:
    prompt = (f"{sk['prompt']}. Art direction: {p['style'].replace('_', ' ')}, {p['lighting']}. Palette {' '.join(p['palette'][:5])}. "
              f"{p['textures']}. Cinematic 16:9 concept frame, no text, no watermark.")
    same = [r for r in rt.ctx.db.all("SELECT id FROM library_assets WHERE owner_id=? AND kind='image' AND description=? "
                                     "AND provider IN ('openai_image','runway')", (rt.owner, prompt)) if r["id"] not in exclude]
    if same:                                   # identical sketch already produced (e.g. unchanged in a new round): reuse, don't pay
        library.record_usage(rt.ctx, same[0]["id"], production_id=rt.pid, project_id=rt.project_id, scene=None, reused=True)
        return same[0]["id"]
    if not gen:
        return None
    price, quality = _sketch_price(rt)
    rid, why = rt.reserve("art_director", gen.name, price)
    if not rid:
        rt.note("budget", f"Boceto omitido: {why}")
        return None
    out = Path(tempfile.mkdtemp(dir=rt.workdir("sketches"))) / "sketch.png"
    try:
        gen.generate(prompt, out, quality=quality)
    except TypeError:
        gen.generate(prompt, out)
    except Exception as e:  # noqa: BLE001
        from .. import budget
        budget.release(rt.ctx, rid)
        rt.note("provider", f"Boceto fallido ({type(e).__name__})")
        return None
    rt.charge("art_director", gen.name, "sketch", price, task_id=task_id, reservation=rid)
    lid, _ = library.add_to_library(rt.ctx, rt.owner, out, kind="image", provider=gen.name, license="generated",
                                    tags=["boceto", "preproducción", p["style"], p["name"]], description=prompt,
                                    style=p["style"], acquisition_cost_usd=price, project_scope=[])
    library.record_usage(rt.ctx, lid, production_id=rt.pid, project_id=rt.project_id, scene=None)
    return lid


def art_approval(rt: Runtime, task: dict, hb) -> dict:
    """Runs only after explicit approval (the orchestrator gates it)."""
    art = _art(rt)
    if art.get("status") != "approved":
        raise RuntimeError("estilo no aprobado")
    return {"approved": art["approved"]}


def visual_bible(rt: Runtime, task: dict, hb) -> dict:
    art = _art(rt)
    ap = art["approved"]
    prop = next((p for p in art.get("proposals", []) if p["id"] == ap["proposal_id"]), None) or ap.get("proposal") or {}
    refs = [i["library_id"] for i in prop.get("images", []) if i.get("library_id")]
    imgs = []
    for lid in refs[:3] + ([art["reference"]] if art.get("reference") else []):
        try:
            imgs.append(library.local_path(rt.ctx, lid))
        except KeyError:
            pass
    hb(0.2, "redactando la Biblia Visual")
    bible = rt.llm("art_director", system=BIBLE_SYSTEM, tool="visual_bible", schema=BIBLE_SCHEMA, task_id=task["id"], images=imgs,
                   prompt=compact({"orden": rt.prod["command"], "propuesta_aprobada": {k: v for k, v in prop.items() if k != "images"},
                                   "notas_usuario": ap.get("notes"), "analisis": art.get("analysis"),
                                   "produccion": rt.spec.get("director", {}).get("title")}), max_tokens=7000)
    bible["reference_images"] = refs
    bible["approved_proposal"] = prop.get("id")
    d = rt.spec.get("director", {})
    sb = d.get("style_bible", {})
    sb.update({"visual_style": f"{bible['style_name']}: {bible['summary']}", "palette": ", ".join(f"{c['name']} {c['hex']}" for c in bible["palette"]),
               "default_grade": bible["default_grade"], "characters": [{"name": c["name"], "look": f"{c['look']}; vestuario: {c['costume']}"}
                                                                         for c in bible["characters"]],
               "music_style": bible.get("music_style") or sb.get("music_style", ""), "narrator_voice": bible.get("narrator_voice") or sb.get("narrator_voice", ""),
               "pace": bible.get("pace") or sb.get("pace", ""), "avoid": bible["constraints"] + [bible["master_prompts"]["negative"]],
               "master_prompt_image": bible["master_prompts"]["image"], "master_prompt_video": bible["master_prompts"]["video"],
               "reference_images": refs})
    d["style_bible"] = sb
    spec = {**rt.spec, "director": d, "visual_bible": bible}
    rt.ctx.db.execute("UPDATE productions SET spec_json=?, updated_at=? WHERE id=?", (dumps(spec), now_iso(), rt.pid))
    rt.spec = spec
    rt.event("bible_ready", f"Biblia Visual: {bible['style_name']}", agent="art_director")
    return {"style_name": bible["style_name"]}


# ---------------------------------------------------------------- user actions

def approve(ctx, pid: str, proposal_id: str, notes: str | None = None) -> None:
    from . import orchestrator
    rt = Runtime(ctx, pid)
    art = _art(rt)
    if art.get("status") != "awaiting":
        raise ValueError("No hay propuestas pendientes de aprobación")
    prop = next((p for p in art.get("proposals", []) if p["id"] == proposal_id), None)
    if not prop:
        raise ValueError("Propuesta no encontrada")
    art.update({"status": "approved", "approved": {"proposal_id": proposal_id, "notes": (notes or "")[:2000], "at": now_iso(),
                                                    "proposal": prop}})
    _set_art(rt, art)
    rt.event("style_approved", f"Estilo aprobado: {prop['name']}", agent="art_director")
    orchestrator.advance(ctx, pid)


def revise(ctx, pid: str, feedback: str, *, combine: list[str] | None = None, reference: str | None = None) -> None:
    """New sketch round from natural-language feedback (and optional reference image / combination)."""
    from . import orchestrator
    rt = Runtime(ctx, pid)
    art = _art(rt)
    if art.get("status") not in ("awaiting",):
        raise ValueError("Las propuestas no admiten cambios en este momento")
    art["status"] = "queued"
    _set_art(rt, art)
    ctx.db.execute("UPDATE production_tasks SET status='pending', attempts=0, input_json=? WHERE production_id=? AND key='art_direction'",
                   (dumps({"feedback": feedback[:3000], "combine": combine or [], "reference": reference}), pid))
    rt.event("art_revision", "Nueva ronda de bocetos solicitada", agent="art_director")
    orchestrator.advance(ctx, pid)
