"""Claude-backed creative planner (script, hook, storyboard, metadata).

Uses the Anthropic Messages API over HTTPS. Requires ANTHROPIC_API_KEY.
Status: implemented against the public API contract; NOT yet verified against
the live API from this build environment (no outbound network). See
DEVELOPMENT_STATUS.md.
"""
from __future__ import annotations

import json
import re

import requests

API_URL = "https://api.anthropic.com/v1/messages"

SYSTEM = """You are the creative director of DerteVideos, an AI video production studio.
Return ONLY a JSON object (no prose, no markdown fences) with these keys:
  hook: string (first 2-3 seconds, spoken),
  script: string (full narration in the requested language, sized to ~2.6 words/second),
  narrative_structure: array of strings,
  storyboard: array of {scene: int, start_s: number, end_s: number, narration: string,
                        visual: string, source: one of ["user_footage","stock","generated_image","generated_video",
                        "animation","motion_graphics","3d","existing_with_effects"], stock_query: string|null},
  music: {mood: string, bpm_range: string},
  sound_effects: array of strings,
  transitions: array of strings,
  color_grade: string,
  thumbnail: {concept: string, text: string},
  metadata: {title: string, description: string, hashtags: array of strings},
  research_notes: array of strings (claims that MUST be fact-checked before publishing)
Scene timings must cover exactly 0..duration_s with no gaps. Prefer user footage when available;
choose generated content only when it clearly improves the video. Never invent facts as certain."""


class PlannerError(Exception):
    pass


def plan_with_claude(api_key: str, model: str, request: dict, available_assets: list[dict], timeout: float = 90) -> tuple[dict, dict]:
    user = {
        "request": request["raw"],
        "parsed_parameters": {k: request[k] for k in ("topic", "duration_s", "platforms", "aspect", "language", "mood",
                                                       "narration", "music") if k in request},
        "available_user_assets": [{"id": a["id"], "kind": a["kind"], "filename": a["filename"],
                                   "duration_s": a.get("duration_s")} for a in available_assets][:50],
    }
    resp = requests.post(API_URL, timeout=timeout, headers={
        "x-api-key": api_key, "anthropic-version": "2023-06-01", "content-type": "application/json",
    }, json={
        "model": model, "max_tokens": 4096, "system": SYSTEM,
        "messages": [{"role": "user", "content": json.dumps(user, ensure_ascii=False)}],
    })
    if resp.status_code != 200:
        raise PlannerError(f"Anthropic API {resp.status_code}: {resp.text[:300]}")
    body = resp.json()
    text = "".join(b.get("text", "") for b in body.get("content", []) if b.get("type") == "text")
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise PlannerError("la respuesta del modelo no contenía JSON")
    try:
        plan = json.loads(m.group(0))
    except json.JSONDecodeError as e:
        raise PlannerError(f"JSON inválido del modelo: {e}") from e
    usage = body.get("usage", {})
    return plan, {"input_tokens": usage.get("input_tokens", 0), "output_tokens": usage.get("output_tokens", 0)}
