"""Deterministic natural-language interpretation (Spanish + English).

This layer always runs, with or without an LLM: it extracts hard parameters
(duration, platforms, aspect, resolution, fps, language, autopublish...) with
explicit rules, so those values never depend on model output. Creative work
(script, hook, storyboard) is delegated to the LLM planner when configured.
It also recognises timeline edit commands ("quita los primeros 3 segundos").
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import asdict, dataclass, field

PLATFORMS = {
    "tiktok": ("tiktok", "9:16"),
    "youtube shorts": ("youtube_shorts", "9:16"),
    "shorts": ("youtube_shorts", "9:16"),
    "reels": ("instagram_reels", "9:16"),
    "instagram": ("instagram_reels", "9:16"),
    "youtube": ("youtube", "16:9"),
    "facebook": ("facebook", "16:9"),
    "linkedin": ("linkedin", "1:1"),
    "x": ("x", "16:9"),
    "twitter": ("x", "16:9"),
    "snapchat": ("snapchat", "9:16"),
}

NUM_WORDS = {
    "un": 1, "una": 1, "uno": 1, "one": 1, "dos": 2, "two": 2, "tres": 3, "three": 3, "cuatro": 4, "four": 4,
    "cinco": 5, "five": 5, "seis": 6, "six": 6, "siete": 7, "seven": 7, "ocho": 8, "eight": 8, "nueve": 9,
    "nine": 9, "diez": 10, "ten": 10, "quince": 15, "fifteen": 15, "veinte": 20, "twenty": 20, "treinta": 30,
    "thirty": 30, "cuarenta": 40, "forty": 40, "cuarenta y cinco": 45, "sesenta": 60, "sixty": 60, "noventa": 90,
}
ORDINALS = {"primer": 1, "primera": 1, "primero": 1, "first": 1, "segunda": 2, "segundo": 2, "second": 2,
            "tercera": 3, "tercero": 3, "third": 3, "cuarta": 4, "cuarto": 4, "fourth": 4, "quinta": 5,
            "quinto": 5, "fifth": 5, "ultima": -1, "ultimo": -1, "last": -1}

MOODS = {
    "dramatic": ["dramatic", "dramatico", "dramatica", "epico", "epica", "epic", "intenso", "intense"],
    "cinematic": ["cinematic", "cinematografico", "cinematografica", "cine"],
    "energetic": ["energetic", "energico", "dinamico", "dinamica", "dynamic", "agresivo", "aggressive", "viral"],
    "calm": ["calm", "tranquilo", "relajado", "relaxing", "suave"],
    "emotional": ["emotional", "emotivo", "emocional", "emotiva"],
    "mysterious": ["mysterious", "misterioso", "misteriosa", "oscuro", "dark", "terror", "horror"],
    "corporate": ["corporate", "corporativo", "profesional", "professional", "business"],
}


def norm(text: str) -> str:
    t = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in t if not unicodedata.combining(ch))


def _num(tok: str) -> float | None:
    tok = tok.strip().replace(",", ".")
    try:
        return float(tok)
    except ValueError:
        return NUM_WORDS.get(tok)


_NUM = r"(\d+(?:[.,]\d+)?|" + "|".join(sorted(map(re.escape, NUM_WORDS), key=len, reverse=True)) + r")"


@dataclass
class ProductionRequest:
    raw: str
    topic: str = ""
    duration_s: float | None = None
    platforms: list[str] = field(default_factory=list)
    aspect: str = "9:16"
    resolution: str = "1080p"
    fps: int = 30
    language: str = "es-ES"
    mood: list[str] = field(default_factory=list)
    narration: bool = False
    subtitles: bool = True
    music: bool = False
    stock_sources: list[str] = field(default_factory=list)
    wants_generated_visuals: bool = False
    publish_requested: bool = False
    autopublish_allowed: bool = False
    schedule_text: str | None = None
    quality_mode: str = "balanced"
    budget_usd: float | None = None
    clip_count: int | None = None
    is_clipping: bool = False
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def parse_request(text: str) -> ProductionRequest:
    t = norm(text)
    r = ProductionRequest(raw=text)

    # duration: "60-second", "60 segundos", "1 minuto", "10-minute", "45s"
    if m := re.search(_NUM + r"\s*(?:-|\s)?\s*(segundos?|seconds?|secs?|s)\b", t):
        r.duration_s = _num(m.group(1))
    elif m := re.search(_NUM + r"\s*(?:-|\s)?\s*(minutos?|minutes?|mins?)\b", t):
        v = _num(m.group(1))
        r.duration_s = v * 60 if v else None

    # platforms (longest names first so "youtube shorts" wins over "youtube")
    found: list[tuple[str, str]] = []
    rest = t
    for name in sorted(PLATFORMS, key=len, reverse=True):
        pat = r"\b" + re.escape(name) + r"\b"
        if re.search(pat, rest):
            found.append(PLATFORMS[name])
            rest = re.sub(pat, " ", rest)
    seen = set()
    r.platforms = [p for p, _ in found if not (p in seen or seen.add(p))]

    # aspect
    if re.search(r"\b9\s*:\s*16\b|vertical", t):
        r.aspect = "9:16"
    elif re.search(r"\b16\s*:\s*9\b|horizontal|landscape|apaisado", t):
        r.aspect = "16:9"
    elif re.search(r"\b1\s*:\s*1\b|cuadrado|square", t):
        r.aspect = "1:1"
    elif re.search(r"\b4\s*:\s*5\b", t):
        r.aspect = "4:5"
    elif found:
        r.aspect = found[0][1]

    if re.search(r"\b4k\b|2160p?|uhd", t):
        r.resolution = "4k"
    elif re.search(r"\b720p\b", t):
        r.resolution = "720p"
    if m := re.search(r"\b(24|25|30|50|60)\s*fps\b", t):
        r.fps = int(m.group(1))

    # language of narration/subtitles
    if re.search(r"(narracion|voz|voice|narration|subtitulos|subtitles)?.{0,20}\b(en ingles|in english|english)\b", t):
        r.language = "en-US"
    if re.search(r"\b(en espanol|spanish|castellano|espanol de espana)\b", t):
        r.language = "es-ES"
    if re.search(r"latino|mexicano|latin american", t):
        r.language = "es-419"

    r.mood = [k for k, words in MOODS.items() if any(re.search(r"\b" + w + r"\b", t) for w in words)]
    r.narration = bool(re.search(r"narracion|narrador|voz en off|voice[- ]?over|narration|locucion|voz\b|voice\b", t))
    r.subtitles = not re.search(r"sin subtitulos|no subtitles|without subtitles", t)
    r.music = bool(re.search(r"music|musica|banda sonora|soundtrack", t)) and not re.search(r"sin musica|no music", t)
    r.stock_sources = [s for s in ("envato", "pexels", "pixabay", "unsplash", "shutterstock", "storyblocks") if s in t]
    r.wants_generated_visuals = bool(re.search(r"generad|generate|animad|animat|ia\b|ai[- ]generated|3d", t))

    r.publish_requested = bool(re.search(r"publica|publish|sube\b|subelo|upload|programa|schedule", t))
    r.autopublish_allowed = r.publish_requested and not re.search(r"no publi|don.?t publish|sin publicar", t)
    if m := re.search(r"(manana|tomorrow|hoy|today|lunes|martes|miercoles|jueves|viernes|sabado|domingo|monday|tuesday|"
                      r"wednesday|thursday|friday|saturday|sunday)[^.,;]*?(\d{1,2}(?::\d{2})?\s*(?:am|pm|h)?)?", t):
        if r.publish_requested:
            r.schedule_text = m.group(0).strip()

    if re.search(r"maxima calidad|maximum quality|mejor calidad posible", t):
        r.quality_mode = "maximum"
    elif re.search(r"profesional|professional|cinematic|cinematografic|4k", t):
        r.quality_mode = "professional"
    elif re.search(r"economic|barato|cheap|economy|low cost", t):
        r.quality_mode = "economy"

    if m := re.search(r"(?:presupuesto|budget|maximo|max)\D{0,15}(\d+(?:[.,]\d+)?)\s*(?:€|eur|euros|\$|usd|dolares|dollars)", t) \
            or re.search(r"(\d+(?:[.,]\d+)?)\s*(?:€|eur|euros|\$|usd)\s*(?:de presupuesto|budget|max)", t):
        r.budget_usd = _num(m.group(1))

    if m := re.search(_NUM + r"\s+(?:clips|cortes|shorts|videos cortos|momentos)", t):
        r.clip_count = int(_num(m.group(1)) or 0) or None
    r.is_clipping = bool(re.search(r"\b(clips?|podcast|entrevista|interview|webinar)\b", t)) and bool(
        re.search(r"extrae|extract|saca|turn|convierte|best|mejores|find|encuentra", t))

    r.topic = _extract_topic(text)
    if r.duration_s is None and not r.is_clipping:
        r.warnings.append("No se indicó duración; se usará 30 s por defecto.")
        r.duration_s = 30.0
    if r.resolution == "4k":
        r.warnings.append("4K solo será nativo si todo el material de origen es 4K; si no, el informe de calidad lo indicará.")
    return r


def _extract_topic(text: str) -> str:
    patterns = [
        r"(?:sobre|acerca de|explicando|que explique|about|explaining|on the topic of)\s+(.+?)(?:[.;]|,\s*(?:usa|use|con|with|en |in |y publ|and publ)|$)",
    ]
    for p in patterns:
        if m := re.search(p, text, re.I):
            return m.group(1).strip().rstrip(".")
    return text.strip()[:140]


# ---------------- timeline edit intents ----------------

@dataclass
class EditIntent:
    op: str
    params: dict

    def to_dict(self) -> dict:
        return {"op": self.op, "params": self.params}


def parse_edit(text: str) -> EditIntent | None:
    t = norm(text)
    if m := re.search(r"(?:quita|elimina|corta|recorta|remove|cut|trim)\s+(?:los\s+|the\s+)?(?:primeros|first)\s+" + _NUM
                      + r"\s*(?:segundos?|seconds?|s)\b", t):
        return EditIntent("trim_start", {"seconds": _num(m.group(1))})
    if m := re.search(r"(?:hazlo|haz el video|make (?:the video|it)|acorta(?:lo)?(?: el video)?|shorten(?: it| the video)?)\s+"
                      + _NUM + r"\s*(?:segundos?|seconds?|s)\s+(?:mas corto|shorter)", t) or \
            re.search(r"(?:acorta|shorten)\D{0,20}" + _NUM + r"\s*(?:segundos?|seconds?)", t):
        return EditIntent("shorten_by", {"seconds": _num(m.group(1))})
    if m := re.search(r"(?:que dure|dejalo en|make it|cut it to|ajusta a|fit to)\s+" + _NUM + r"\s*(?:segundos?|seconds?|s)\b", t):
        return EditIntent("fit_duration", {"seconds": _num(m.group(1))})
    ords = "|".join(ORDINALS)
    if m := re.search(r"(?:mueve|move|pon|put)\s+(?:la\s+|el\s+|the\s+)?(" + ords + r")\s+(?:escena|clip|plano|scene|shot)"
                      r".{0,30}?(antes de la introduccion|before the intro\w*|al principio|al inicio|to the start|first|primero|"
                      r"al final|to the end|last)", t):
        to_end = bool(re.search(r"al final|to the end|\blast\b", m.group(2)))
        return EditIntent("move_clip", {"from": ORDINALS[m.group(1)], "to": -1 if to_end else 1})
    if m := re.search(r"(?:elimina|borra|quita|delete|remove)\s+(?:la\s+|el\s+|the\s+)?(" + ords + r")\s+(?:escena|clip|plano|scene|shot)", t):
        return EditIntent("remove_clip", {"index": ORDINALS[m.group(1)]})
    if re.search(r"(?:quita|elimina|desactiva|remove|disable|hide)\s+(?:los\s+|the\s+)?(?:subtitulos|subtitles|captions)", t):
        return EditIntent("subtitles", {"enabled": False})
    if re.search(r"(?:pon|anade|activa|add|enable|show)\s+(?:los\s+|the\s+)?(?:subtitulos|subtitles|captions)", t):
        return EditIntent("subtitles", {"enabled": True})
    if re.search(r"(?:silencia|mute|quita el audio|remove (?:the )?audio)", t):
        return EditIntent("mute_main", {"muted": True})
    if m := re.search(r"(?:subtitulos|subtitles|captions).{0,20}(?:arriba|top|centro|center|middle|abajo|bottom)", t):
        pos = "top" if re.search(r"arriba|top", m.group(0)) else "center" if re.search(r"centro|center|middle", m.group(0)) else "bottom"
        return EditIntent("subtitle_position", {"position": pos})
    return None
