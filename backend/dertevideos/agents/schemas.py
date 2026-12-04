"""Structured outputs (JSON Schema) for every LLM-backed agent."""

S = {"type": "string"}
N = {"type": "number"}
I = {"type": "integer"}
B = {"type": "boolean"}
SA = {"type": "array", "items": S}


def obj(props: dict, required: list[str] | None = None) -> dict:
    return {"type": "object", "properties": props, "required": required or list(props)}


DIRECTOR = obj({
    "title": S, "logline": S, "duration_s": N, "audience": S,
    "style_bible": obj({
        "visual_style": S, "palette": S, "default_grade": {"type": "string", "enum": [
            "neutral", "warm_epic", "teal_orange", "cold_dramatic", "archive_sepia", "night_blue"]},
        "music_style": S, "narrator_voice": S, "pace": S,
        "characters": {"type": "array", "items": obj({"name": S, "look": S})},
        "settings": SA, "avoid": SA}),
    "acts": {"type": "array", "items": obj({"title": S, "purpose": S, "duration_s": N})},
    "research_questions": SA,
    "search_terms": SA,
    "visual_strategy": S,
    "risks": SA,
})

RESEARCH = obj({
    "summary": S,
    "facts": {"type": "array", "items": obj({
        "id": S, "claim": S, "date": S, "people": SA, "places": SA, "source_ids": SA,
        "certainty": {"type": "string", "enum": ["documentado", "debatido", "hipótesis", "recreación"]}})},
    "timeline": {"type": "array", "items": obj({"year": S, "label": S})},
    "places": {"type": "array", "items": obj({"name": S, "lat": N, "lon": N, "era_name": S})},
    "characters": {"type": "array", "items": obj({"name": S, "role": S, "dates": S})},
    "open_questions": SA,
}, ["summary", "facts", "timeline", "places", "characters"])

_SCENE = obj({
    "scene": I, "narration": S, "visual_intent": S, "emotion": S,
    "delivery": obj({"pace": S, "intensity": N, "pauses": S, "emphasis": SA}, ["pace", "intensity"]),
    "fact_ids": SA})
_SEQ = obj({"seq": I, "title": S, "purpose": S, "scenes": {"type": "array", "items": _SCENE}})
SCRIPT = obj({"title": S, "sequences": {"type": "array", "items": _SEQ}})

RETENTION = obj({
    "hook_assessment": S,
    "edits": {"type": "array", "items": obj({
        "scene": I, "issue": S, "new_narration": S,
        "kind": {"type": "string", "enum": ["hook", "curiosity", "tension", "payoff", "pacing", "redundancy", "ending", "clarity"]}})},
    "remove_scenes": {"type": "array", "items": I},
    "retention_map": {"type": "array", "items": obj({"scene": I, "beat": S, "energy": N})},
}, ["hook_assessment", "edits", "remove_scenes"])

SHOT = obj({
    "visual_type": {"type": "string", "enum": [
        "stock_video", "stock_image", "archive_image", "generated_image", "generated_video",
        "map", "timeline", "title", "quote", "text_reveal", "render_3d"]},
    "description": S, "scene_3d": S, "blender_equivalent": {"type": "boolean"}, "search_query": S, "era": S, "location": S,
    "camera": {"type": "string", "enum": ["push_in", "pull_out", "pan_left", "pan_right", "tilt_up", "drift", "static"]},
    "weight": N, "speed": N, "overlay_text": S, "generation_prompt": S,
    "map": obj({"view_start": {"type": "array", "items": N}, "view_end": {"type": "array", "items": N}, "title": S,
                "points": {"type": "array", "items": obj({"name": S, "lat": N, "lon": N, "at": N})},
                "routes": {"type": "array", "items": obj({"path": {"type": "array", "items": {"type": "array", "items": N}},
                                                          "from": N, "to": N, "color": S, "label": S}, ["path"])}}, []),
    "timeline": obj({"title": S, "events": {"type": "array", "items": obj({"year": S, "label": S})}}, []),
    "title": obj({"title": S, "subtitle": S}, []),
    "quote": obj({"text": S, "attribution": S}, []),
}, ["visual_type", "description", "camera", "weight"])

STORYBOARD = obj({
    "scenes": {"type": "array", "items": obj({
        "scene": I, "grade": S,
        "transition_out": {"type": "string", "enum": ["cut", "dissolve", "fadeblack", "fade", "smoothleft"]},
        "j_cut": B,
        "music": obj({"mood": {"type": "string", "enum": ["epic", "tension", "melancholy", "mystery", "wonder", "calm", "silence"]},
                      "intensity": N}),
        "sfx": SA,
        "shots": {"type": "array", "items": SHOT}})},
})

QC_REVIEW = obj({
    "issues": {"type": "array", "items": obj({
        "scene": I, "severity": {"type": "string", "enum": ["alta", "media", "baja"]},
        "kind": {"type": "string", "enum": ["histórico", "narrativa_débil", "repetición", "claridad", "tono"]},
        "problem": S, "fixed_narration": S})},
}, ["issues"])

METADATA = obj({
    "title": S, "description": S, "tags": SA, "thumbnail_text": S,
})
