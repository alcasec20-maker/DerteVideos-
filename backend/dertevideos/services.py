"""Application context and domain services shared by the API and the workers."""
from __future__ import annotations

import mimetypes
from dataclasses import dataclass
from pathlib import Path

from .config import Settings, load_settings
from .db import Database, dumps, loads, new_id, now_iso
from .jobs.queue import JobQueue
from .media.render import AssetRef
from .security import SecretBox
from .storage import LocalStorage, safe_filename
from .timeline import Timeline


@dataclass
class Context:
    settings: Settings
    db: Database
    storage: LocalStorage
    queue: JobQueue
    secrets: SecretBox


def build_context(settings: Settings | None = None) -> Context:
    s = settings or load_settings()
    s.data_dir.mkdir(parents=True, exist_ok=True)
    s.work_dir.mkdir(parents=True, exist_ok=True)
    db = Database(s.database_path)
    db.migrate()
    return Context(settings=s, db=db, storage=LocalStorage(s.storage_dir),
                   queue=JobQueue(db, s.worker_lease_seconds), secrets=SecretBox(s.encryption_key, s.secret_key, s.encryption_fallbacks))


# ---------------- projects ----------------

def create_project(ctx: Context, owner_id: str, name: str, *, budget_usd: float = 5.0, mode: str = "supervised",
                   quality_mode: str = "balanced") -> dict:
    pid = new_id("prj_")
    now = now_iso()
    ctx.db.insert("projects", {"id": pid, "owner_id": owner_id, "name": name.strip()[:200] or "Proyecto sin título",
                               "status": "draft", "mode": mode, "quality_mode": quality_mode, "budget_usd": budget_usd,
                               "settings_json": "{}", "created_at": now, "updated_at": now})
    save_timeline(ctx, pid, Timeline(), author="user", note="timeline inicial")
    return ctx.db.one("SELECT * FROM projects WHERE id=?", (pid,))


def touch_project(ctx: Context, pid: str, **values) -> None:
    ctx.db.update("projects", pid, {**values, "updated_at": now_iso()})


# ---------------- timelines ----------------

def latest_timeline(ctx: Context, pid: str) -> tuple[int, Timeline]:
    row = ctx.db.one("SELECT version, data_json FROM timelines WHERE project_id=? ORDER BY version DESC LIMIT 1", (pid,))
    if not row:
        return 0, Timeline()
    return row["version"], Timeline.model_validate(loads(row["data_json"]))


def get_timeline(ctx: Context, pid: str, version: int) -> Timeline | None:
    row = ctx.db.one("SELECT data_json FROM timelines WHERE project_id=? AND version=?", (pid, version))
    return Timeline.model_validate(loads(row["data_json"])) if row else None


def save_timeline(ctx: Context, pid: str, tl: Timeline, *, author: str, note: str = "") -> int:
    with ctx.db.tx() as c:
        cur = c.execute("SELECT COALESCE(MAX(version),0) FROM timelines WHERE project_id=?", (pid,)).fetchone()[0]
        v = cur + 1
        c.execute("INSERT INTO timelines (id, project_id, version, data_json, author, note, created_at) VALUES (?,?,?,?,?,?,?)",
                  (new_id("tl_"), pid, v, dumps(tl.model_dump()), author, note[:300], now_iso()))
        c.execute("UPDATE projects SET updated_at=? WHERE id=?", (now_iso(), pid))
    return v


def validate_timeline_assets(ctx: Context, pid: str, tl: Timeline) -> list[str]:
    errors = []
    assets = {a["id"]: a for a in ctx.db.all("SELECT id, kind, duration_s FROM assets WHERE project_id=?", (pid,))}
    for tr in tl.tracks:
        for c in tr.clips:
            a = assets.get(c.asset_id)
            if not a:
                errors.append(f"{tr.id}/{c.id}: el asset no pertenece al proyecto")
            elif tr.kind == "video" and a["kind"] not in ("video", "image"):
                errors.append(f"{tr.id}/{c.id}: un asset de tipo {a['kind']} no puede ir en vídeo")
            elif tr.kind == "audio" and a["kind"] not in ("audio", "video"):
                errors.append(f"{tr.id}/{c.id}: un asset de tipo {a['kind']} no puede ir en audio")
            elif a["duration_s"] and c.out_s > a["duration_s"] + 0.05:
                errors.append(f"{tr.id}/{c.id}: out_s {c.out_s} supera la duración del asset ({a['duration_s']:.2f}s)")
    return errors


# ---------------- assets ----------------

def asset_key(pid: str, aid: str, filename: str) -> str:
    return f"projects/{pid}/assets/{aid}/{safe_filename(filename)}"


def register_file_asset(ctx: Context, pid: str, src: Path, filename: str, *, origin: str, kind: str = "other",
                        extra: dict | None = None) -> str:
    aid = new_id("ast_")
    key = asset_key(pid, aid, filename)
    size = ctx.storage.put_file(key, src)
    ctx.db.insert("assets", {
        "id": aid, "project_id": pid, "kind": kind, "origin": origin, "filename": safe_filename(filename),
        "storage_key": key, "mime": mimetypes.guess_type(filename)[0] or "", "size_bytes": size, "sha256": "",
        "duration_s": None, "width": None, "height": None, "fps": None, "has_audio": 0, "quality_class": None,
        "probe_json": "{}", "analysis_json": dumps(extra or {}), "proxy_key": None, "thumb_key": None,
        "created_at": now_iso()})
    return aid


def asset_refs(ctx: Context, pid: str, ids: set[str]) -> dict[str, AssetRef]:
    if not ids:
        return {}
    marks = ",".join("?" for _ in ids)
    rows = ctx.db.all(f"SELECT * FROM assets WHERE project_id=? AND id IN ({marks})", (pid, *ids))
    return {r["id"]: AssetRef(id=r["id"], path=ctx.storage.local_path(r["storage_key"]), kind=r["kind"],
                              has_audio=bool(r["has_audio"]), width=r["width"], height=r["height"],
                              duration_s=r["duration_s"]) for r in rows}


def spent_usd(ctx: Context, pid: str) -> float:
    row = ctx.db.one("SELECT COALESCE(SUM(amount_usd),0) AS s FROM cost_entries WHERE project_id=? AND kind='actual'", (pid,))
    return float(row["s"]) if row else 0.0


def record_cost(ctx: Context, pid: str, job_id: str | None, category: str, kind: str, amount: float, **detail) -> None:
    ctx.db.insert("cost_entries", {"id": new_id(), "project_id": pid, "job_id": job_id, "category": category, "kind": kind,
                                   "amount_usd": round(amount, 6), "detail_json": dumps(detail), "created_at": now_iso()})
