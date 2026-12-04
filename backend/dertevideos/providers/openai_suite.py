"""OpenAI services for DerteVideos: dynamic model routing, embeddings, frame
vision analysis (cataloguing, relevance, defects). Official REST API only.
Status: implemented against the public API; not verified live from the build
environment (its proxy blocks api.openai.com)."""
from __future__ import annotations

import base64
import io
import json
import os
from pathlib import Path

import numpy as np
import requests
from PIL import Image

# task -> quality tier -> model. Overridable with DV_OPENAI_MODELS='{"vision":{"balanced":"..."}}'
DEFAULT_ROUTES = {
    "vision": {"economy": "gpt-4.1-mini", "balanced": "gpt-4.1-mini", "professional": "gpt-4.1", "maximum": "gpt-4.1"},
    "embeddings": {"economy": "text-embedding-3-small", "balanced": "text-embedding-3-small",
                   "professional": "text-embedding-3-small", "maximum": "text-embedding-3-large"},
    "image": {"economy": "gpt-image-1", "balanced": "gpt-image-1", "professional": "gpt-image-1", "maximum": "gpt-image-1"},
    "image_quality": {"economy": "low", "balanced": "medium", "professional": "high", "maximum": "high"},
    "transcribe": {"economy": "whisper-1", "balanced": "whisper-1", "professional": "whisper-1", "maximum": "whisper-1"},
    "tts": {"economy": "gpt-4o-mini-tts", "balanced": "gpt-4o-mini-tts", "professional": "gpt-4o-mini-tts", "maximum": "gpt-4o-mini-tts"},
}
# fallbacks tried in order if the routed model is not available to the account
FALLBACKS = {"vision": ["gpt-4.1-mini", "gpt-4o-mini", "gpt-4o"], "embeddings": ["text-embedding-3-small", "text-embedding-3-large"],
             "image": ["gpt-image-1", "dall-e-3"]}
# USD prices (assumptions, configurable through DV_PRICE_TABLE_JSON keys below)
PRICE = {"vision_call": 0.004, "embedding_per_mtok": 0.02, "image_low": 0.02, "image_medium": 0.07, "image_high": 0.19}


class OpenAIError(Exception):
    pass


class OpenAISuite:
    BASE = "https://api.openai.com/v1"

    def __init__(self, api_key: str, quality: str = "maximum"):
        self.key, self.quality = api_key, quality
        self._available: set[str] | None = None
        try:
            over = json.loads(os.environ.get("DV_OPENAI_MODELS", "{}"))
        except json.JSONDecodeError:
            over = {}
        self.routes = {k: {**v, **over.get(k, {})} for k, v in DEFAULT_ROUTES.items()}

    def _h(self):
        return {"Authorization": f"Bearer {self.key}"}

    def available_models(self) -> set[str]:
        if self._available is None:
            try:
                r = requests.get(f"{self.BASE}/models", headers=self._h(), timeout=20)
                self._available = {m["id"] for m in r.json().get("data", [])} if r.status_code == 200 else set()
            except requests.RequestException:
                self._available = set()
        return self._available

    def model(self, task: str, quality: str | None = None) -> str:
        want = self.routes[task][quality or self.quality]
        av = self.available_models()
        if not av or want in av:
            return want
        for m in FALLBACKS.get(task, []):
            if m in av:
                return m
        return want

    # ---------------- embeddings
    def embed(self, texts: list[str]) -> tuple[list[np.ndarray], str, int]:
        model = self.model("embeddings")
        r = requests.post(f"{self.BASE}/embeddings", headers=self._h(), timeout=60,
                          json={"model": model, "input": [t[:8000] for t in texts]})
        if r.status_code != 200:
            raise OpenAIError(f"embeddings {r.status_code}: {r.text[:200]}")
        d = r.json()
        vecs = [np.asarray(x["embedding"], dtype=np.float32) for x in sorted(d["data"], key=lambda x: x["index"])]
        return vecs, model, d.get("usage", {}).get("total_tokens", 0)

    # ---------------- vision
    @staticmethod
    def _img_b64(path: Path, max_side: int = 768) -> str:
        with Image.open(path) as im:
            im = im.convert("RGB")
            im.thumbnail((max_side, max_side))
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=85)
        return base64.b64encode(buf.getvalue()).decode()

    def vision_json(self, frames: list[Path], instruction: str, schema: dict, quality: str | None = None) -> dict:
        model = self.model("vision", quality)
        content = [{"type": "text", "text": instruction}] + [
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{self._img_b64(f)}", "detail": "low"}} for f in frames]
        r = requests.post(f"{self.BASE}/chat/completions", headers=self._h(), timeout=90, json={
            "model": model, "messages": [{"role": "user", "content": content}],
            "response_format": {"type": "json_schema", "json_schema": {"name": "analysis", "schema": schema, "strict": True}}})
        if r.status_code != 200:
            raise OpenAIError(f"vision {r.status_code}: {r.text[:200]}")
        return json.loads(r.json()["choices"][0]["message"]["content"])

    def catalogue(self, frames: list[Path], query: str = "") -> dict:
        schema = {"type": "object", "additionalProperties": False,
                  "required": ["description", "tags", "era", "location", "quality", "watermark", "burned_text", "relevance", "ai_artifacts"],
                  "properties": {"description": {"type": "string"}, "tags": {"type": "array", "items": {"type": "string"}},
                                 "era": {"type": "string"}, "location": {"type": "string"},
                                 "quality": {"type": "integer"}, "watermark": {"type": "boolean"}, "burned_text": {"type": "boolean"},
                                 "relevance": {"type": "number"}, "ai_artifacts": {"type": "boolean"}}}
        instr = ("Analiza estos fotogramas para catalogarlos en una biblioteca de documentales. Devuelve: descripción visual "
                 "concreta en español (1–2 frases), 5–12 etiquetas (español e inglés), época histórica representada (o 'moderna'), "
                 "lugar aparente, calidad técnica 1–5 (nitidez, exposición, compresión), si hay marca de agua, si hay texto "
                 "incrustado, si hay artefactos típicos de IA (manos/caras deformes, texto ilegible), y relevancia 0–1 para: "
                 f"«{query or 'uso general'}».")
        return self.vision_json(frames, instr, schema)


def frames_of(path: Path, kind: str, workdir: Path, n: int = 3, ffmpeg_bin: str = "ffmpeg", duration: float | None = None) -> list[Path]:
    import subprocess
    if kind in ("image", "map", "texture"):
        return [path]
    out = []
    dur = duration or 4.0
    for k in range(n):
        f = workdir / f"{path.stem}_{k}.jpg"
        subprocess.run([ffmpeg_bin, "-loglevel", "error", "-y", "-ss", f"{dur * (k + 1) / (n + 1):.2f}", "-i", str(path),
                        "-frames:v", "1", "-vf", "scale=768:-2", str(f)], capture_output=True, timeout=60)
        if f.exists():
            out.append(f)
    return out


def cosine(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-9))
