"""Persistent audiovisual library shared across productions.

* Deduplication: exact (SHA-256) and perceptual (64-bit dHash, Hamming <= 6).
* Search: TF-IDF over character n-grams (robust to Spanish/English inflection:
  romano/romana/roman) on tags + description + era + location + style, plus
  boosts for era/location match and native resolution, and a penalty for heavy
  reuse so documentaries don't look alike. Fully offline. An embedding provider
  can replace the scorer later behind `search()`.
* Licence gate: only commercially usable assets whose project scope allows the
  requesting project are returned.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

from .db import dumps, loads, new_id, now_iso
from .media import probe as probe_mod
from .storage import safe_filename

LIB_KINDS = {"video", "image", "music", "sfx", "model3d", "texture", "character", "set", "animation", "template", "map", "voice"}


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while b := f.read(1 << 20):
            h.update(b)
    return h.hexdigest()


def dhash_image(img: Image.Image) -> str | None:
    small = np.asarray(img.convert("L").resize((64, 64)), dtype=np.float32)
    if small.std() < 6:          # flat/near-uniform frames carry no identity: no perceptual dedupe
        return None
    g = img.convert("L").resize((9, 8), Image.LANCZOS)
    a = np.asarray(g, dtype=np.int16)
    bits = (a[:, 1:] > a[:, :-1]).flatten()
    return f"{int(''.join('1' if b else '0' for b in bits), 2):016x}"


def phash_file(p: Path, kind: str, duration: float | None, ffmpeg_bin: str = "ffmpeg") -> str | None:
    try:
        if kind == "image":
            with Image.open(p) as im:
                return dhash_image(im)
        if kind == "video":
            with tempfile.TemporaryDirectory() as td:
                fr = Path(td) / "f.png"
                at = (duration or 2) / 2
                subprocess.run([ffmpeg_bin, "-loglevel", "error", "-y", "-ss", f"{at:.2f}", "-i", str(p), "-frames:v", "1",
                                "-vf", "scale=64:-2", str(fr)], check=True, timeout=60)
                with Image.open(fr) as im:
                    return dhash_image(im)
    except Exception:  # noqa: BLE001
        return None
    return None


def hamming(a: str, b: str) -> int:
    return bin(int(a, 16) ^ int(b, 16)).count("1")


def add_to_library(ctx, owner_id: str, src: Path, *, kind: str, provider: str, license: str, filename: str | None = None,
                   provider_asset_id: str | None = None, source_url: str | None = None, license_url: str | None = None,
                   attribution: str | None = None, commercial_ok: bool = True, requires_attribution: bool = False,
                   project_scope: list[str] | None = None, tags: list[str] | str = "", description: str = "",
                   era: str | None = None, location: str | None = None, style: str | None = None,
                   acquisition_cost_usd: float = 0.0) -> tuple[str, bool]:
    """Returns (library_asset_id, created). Duplicates return the existing id."""
    if kind not in LIB_KINDS:
        raise ValueError(f"tipo de biblioteca inválido: {kind}")
    digest = sha256_file(src)
    dup = ctx.db.one("SELECT id FROM library_assets WHERE owner_id=? AND sha256=?", (owner_id, digest))
    if dup:
        return dup["id"], False
    info = None
    if kind in ("video", "image", "music", "sfx", "voice", "animation", "map", "texture"):
        try:
            info = probe_mod.probe(src, ctx.settings.ffprobe_bin)
        except probe_mod.ProbeError:
            info = None
    ph = phash_file(src, "video" if kind in ("video", "animation") else "image" if kind in ("image", "map", "texture") else "",
                    info.duration_s if info else None, ctx.settings.ffmpeg_bin)
    if ph:
        for r in ctx.db.all("SELECT id, phash FROM library_assets WHERE owner_id=? AND kind=? AND phash IS NOT NULL",
                            (owner_id, kind)):
            if hamming(ph, r["phash"]) <= 4 and kind in ("image", "map", "texture"):
                return r["id"], False
    lid = new_id("lib_")
    fname = safe_filename(filename or src.name)
    key = f"library/{owner_id}/{lid}/{fname}"
    ctx.storage.put_file(key, src)
    tag_str = tags if isinstance(tags, str) else ", ".join(t for t in tags if t)
    ctx.db.insert("library_assets", {
        "id": lid, "owner_id": owner_id, "kind": kind, "storage_key": key, "filename": fname, "provider": provider,
        "provider_asset_id": provider_asset_id, "source_url": source_url, "license": license, "license_url": license_url,
        "attribution": attribution, "commercial_ok": int(commercial_ok), "requires_attribution": int(requires_attribution),
        "project_scope": dumps(project_scope or []), "tags": tag_str[:2000], "description": description[:4000],
        "era": era, "location": location, "style": style,
        "width": info.width if info else None, "height": info.height if info else None,
        "duration_s": info.duration_s if info else None,
        "quality_class": probe_mod.quality_class(info.width, info.height) if info else None,
        "acquisition_cost_usd": acquisition_cost_usd, "sha256": digest, "phash": ph, "usage_count": 0, "created_at": now_iso()})
    return lid, True


def _doc(r: dict) -> str:
    return " ".join(str(x or "") for x in (r["tags"], r["description"], r["era"], r["location"], r["style"],
                                           r["filename"].rsplit(".", 1)[0].replace("_", " ")))


def ensure_embeddings(ctx, owner_id: str, embed_fn, limit: int = 256) -> int:
    """Embed library assets that have no vector yet (batch). embed_fn(texts)->(vectors, model)."""
    rows = ctx.db.all("SELECT * FROM library_assets WHERE owner_id=? AND embedding IS NULL ORDER BY created_at DESC LIMIT ?",
                      (owner_id, limit))
    if not rows:
        return 0
    vecs, model = embed_fn([_doc(r) for r in rows])
    for r, v in zip(rows, vecs):
        ctx.db.execute("UPDATE library_assets SET embedding=?, embedding_model=? WHERE id=?",
                       (np.asarray(v, dtype=np.float32).tobytes(), model, r["id"]))
    return len(rows)


def search(ctx, owner_id: str, query: str, *, kinds: list[str] | None = None, project_id: str | None = None,
           era: str | None = None, location: str | None = None, min_short_side: int | None = None,
           exclude: set[str] | None = None, limit: int = 10, min_score: float = 0.08, query_vec=None) -> list[dict]:
    """Hybrid search: 0.65·cosine(OpenAI embedding) + 0.35·TF-IDF when vectors exist; TF-IDF otherwise."""
    rows = ctx.db.all("SELECT * FROM library_assets WHERE owner_id=? AND commercial_ok=1", (owner_id,))
    if kinds:
        rows = [r for r in rows if r["kind"] in kinds]
    if project_id:
        rows = [r for r in rows if not loads(r["project_scope"], []) or project_id in loads(r["project_scope"], [])]
    if exclude:
        rows = [r for r in rows if r["id"] not in exclude]
    if not rows or not query.strip():
        return []
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.metrics.pairwise import cosine_similarity
    docs = [_doc(r).lower() for r in rows]
    vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True, strip_accents="unicode")
    m = vec.fit_transform(docs + [query.lower()])
    sims = cosine_similarity(m[-1], m[:-1]).flatten()
    qv = np.asarray(query_vec, dtype=np.float32) if query_vec is not None else None
    out = []
    for r, s in zip(rows, sims):
        score = float(s)
        if qv is not None and r.get("embedding"):
            v = np.frombuffer(r["embedding"], dtype=np.float32)
            if v.shape == qv.shape:
                cos = float(np.dot(v, qv) / (np.linalg.norm(v) * np.linalg.norm(qv) + 1e-9))
                score = 0.65 * max(0.0, (cos - 0.15) / 0.6) + 0.35 * score
        if era and r["era"] and era.lower() in r["era"].lower():
            score += 0.15
        if location and r["location"] and location.lower() in r["location"].lower():
            score += 0.1
        short = min(r["width"] or 0, r["height"] or 0)
        if min_short_side and short and short < min_short_side:
            score -= 0.05
        score -= min(0.15, 0.02 * r["usage_count"])
        if score >= min_score:
            out.append({**r, "score": round(score, 4)})
    out.sort(key=lambda r: r["score"], reverse=True)
    return out[:limit]


def record_usage(ctx, lid: str, *, production_id: str | None, project_id: str | None, scene: int | None,
                 in_s: float | None = None, out_s: float | None = None, reused: bool = False) -> float:
    row = ctx.db.one("SELECT acquisition_cost_usd, usage_count FROM library_assets WHERE id=?", (lid,))
    saved = float(row["acquisition_cost_usd"]) if reused and row else 0.0
    ctx.db.insert("library_usage", {"id": new_id(), "library_asset_id": lid, "production_id": production_id,
                                    "project_id": project_id, "scene": scene, "in_s": in_s, "out_s": out_s,
                                    "saved_usd": saved, "created_at": now_iso()})
    ctx.db.execute("UPDATE library_assets SET usage_count=usage_count+1 WHERE id=?", (lid,))
    return saved


def public(r: dict) -> dict:
    keys = ("id", "kind", "filename", "embedding_model", "provider", "source_url", "license", "license_url", "attribution", "tags", "description",
            "era", "location", "style", "width", "height", "duration_s", "quality_class", "acquisition_cost_usd",
            "usage_count", "created_at", "requires_attribution")
    d = {k: r.get(k) for k in keys}
    d["project_scope"] = loads(r.get("project_scope"), [])
    d["vision"] = loads(r.get("vision_json"), None) if r.get("vision_json") else None
    if "score" in r:
        d["score"] = r["score"]
    return d


def local_path(ctx, lid: str) -> Path:
    r = ctx.db.one("SELECT storage_key FROM library_assets WHERE id=?", (lid,))
    if not r:
        raise KeyError(lid)
    return ctx.storage.local_path(r["storage_key"])
