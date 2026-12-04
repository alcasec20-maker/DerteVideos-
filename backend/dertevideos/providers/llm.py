"""LLM client with guaranteed structured output.

Claude is called through the Messages API with structured outputs
(output_config.format = json_schema), so the response is a JSON object that
matches the schema. Verified live against the Anthropic API.
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass

import requests


class LLMError(Exception):
    pass


@dataclass
class LLMUsage:
    model: str
    input_tokens: int
    output_tokens: int


class LLM:
    name = "base"

    def structured(self, *, system: str, prompt: str, schema: dict, tool: str, heavy: bool = False,
                   max_tokens: int = 8000) -> tuple[dict, LLMUsage]:
        raise NotImplementedError


def strictify(schema):
    """Adapt a JSON Schema to Claude structured outputs: every object gets
    additionalProperties=false and all its properties required (keeps the
    optional-parameter count at zero); unsupported numeric/length keywords removed."""
    if isinstance(schema, dict):
        out = {k: strictify(v) for k, v in schema.items() if k not in ("minimum", "maximum", "minLength", "maxLength")}
        if out.get("type") == "object":
            props = out.get("properties", {})
            out["required"] = list(props)
            out["additionalProperties"] = False
        return out
    if isinstance(schema, list):
        return [strictify(x) for x in schema]
    return schema


class ClaudeLLM(LLM):
    name = "anthropic"
    URL = "https://api.anthropic.com/v1/messages"

    def __init__(self, api_key: str, model: str | None = None, heavy_model: str | None = None, timeout: float = 600):
        self.api_key = api_key
        self.model = model or os.environ.get("DV_CLAUDE_MODEL", "claude-sonnet-5-5")
        self.heavy_model = heavy_model or os.environ.get("DV_CLAUDE_MODEL_HEAVY", "claude-opus-5-5")
        self.timeout = timeout

    def structured(self, *, system, prompt, schema, tool, heavy=False, max_tokens=8000, images=None):
        model = self.heavy_model if heavy else self.model
        content = prompt
        if images:   # reference images (e.g. user artistic reference, sketches)
            import base64
            from io import BytesIO
            from PIL import Image
            content = []
            for pth in images[:6]:
                with Image.open(pth) as im:
                    im = im.convert("RGB")
                    im.thumbnail((1024, 1024))
                    buf = BytesIO()
                    im.save(buf, "JPEG", quality=85)
                content.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                            "data": base64.b64encode(buf.getvalue()).decode()}})
            content.append({"type": "text", "text": prompt})
        body = {
            "model": model, "max_tokens": max_tokens,
            "system": system + f"\n\nDevuelve únicamente el objeto JSON «{tool}» conforme al esquema.",
            "messages": [{"role": "user", "content": content}],
            "output_config": {"format": {"type": "json_schema", "schema": strictify(schema)}},
        }
        last = None
        for attempt in range(3):
            try:
                r = requests.post(self.URL, json=body, timeout=self.timeout, headers={
                    "x-api-key": self.api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
            except requests.RequestException as e:
                last = f"red: {type(e).__name__}"
                time.sleep(2 ** attempt)
                continue
            if r.status_code in (429, 500, 502, 503, 529):
                last = f"HTTP {r.status_code}"
                time.sleep(min(60, int(r.headers.get("retry-after", 2 ** (attempt + 2)))))
                continue
            if r.status_code != 200:
                raise LLMError(f"Anthropic {r.status_code}: {r.text[:400]}")
            data = r.json()
            u = data.get("usage", {})
            usage = LLMUsage(model, u.get("input_tokens", 0), u.get("output_tokens", 0))
            stop = data.get("stop_reason")
            text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
            if stop == "max_tokens" and attempt < 2:
                body["max_tokens"] = min(64000, int(body["max_tokens"] * 1.8))
                last = "max_tokens"
                continue
            if stop == "refusal":
                raise LLMError("el modelo rechazó la petición")
            try:
                out = json.loads(text)
            except json.JSONDecodeError as e:
                raise LLMError(f"salida no JSON ({stop}): {e}") from e
            missing = [k for k in schema.get("required", []) if k not in out]
            if missing:
                raise LLMError(f"faltan campos en la salida: {missing}")
            out["_usage"] = None
            out.pop("_usage")
            return out, usage
        raise LLMError(f"Anthropic no disponible tras reintentos ({last})")


def compact(obj, limit: int = 60000) -> str:
    s = json.dumps(obj, ensure_ascii=False)
    return s if len(s) <= limit else s[:limit] + "…(truncado)"
