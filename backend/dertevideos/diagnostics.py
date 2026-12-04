"""Cross-process diagnostics: every API/worker process records what it can see — which credential
variables are present (names only), the database it uses, the fingerprint of its encryption key,
Blender/FFmpeg availability. The API compares them so configuration drift between containers
(missing env_file, different volume, different key) is visible instead of silent."""
from __future__ import annotations

import os
import shutil
import socket
from datetime import datetime, timedelta, timezone

from .credentials import ENV_ALIASES, PROVIDERS, env_value
from .db import dumps, loads, now_iso

PROCESS_ID = f"{socket.gethostname()}:{os.getpid()}"
_started = now_iso()


def snapshot(ctx, role: str) -> dict:
    env = {}
    for p in PROVIDERS:
        if PROVIDERS[p][0] or p in ENV_ALIASES:
            _, var = env_value(p)
            env[p] = var             # name of the variable that provided it, or None
    from .media.blender import engine
    return {"role": role, "env_mode": os.environ.get("DV_ENV", "development"), "data_dir": str(ctx.settings.data_dir),
            "database": str(ctx.settings.database_path), "db_exists": ctx.settings.database_path.exists(),
            "key_fingerprint": ctx.secrets.fingerprint, "key_sources": ctx.settings.key_sources,
            "env_credentials": env, "blender": engine.binary_info(), "ffmpeg": shutil.which(ctx.settings.ffmpeg_bin) or ctx.settings.ffmpeg_bin,
            "agent_id_env": bool(os.environ.get("ANTHROPIC_AGENT_ID")), "git_sha": __import__("dertevideos.version", fromlist=["sha"]).sha()}


def report(ctx, role: str) -> None:
    info = snapshot(ctx, role)
    ctx.db.execute("INSERT INTO process_status(process_id, role, host, pid, started_at, seen_at, info_json) VALUES (?,?,?,?,?,?,?) "
                   "ON CONFLICT(process_id) DO UPDATE SET seen_at=excluded.seen_at, info_json=excluded.info_json, role=excluded.role",
                   (PROCESS_ID, role, socket.gethostname(), os.getpid(), _started, now_iso(), dumps(info)))


def overview(ctx) -> dict:
    report(ctx, "api")
    cutoff = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat(timespec="milliseconds")
    rows = ctx.db.all("SELECT * FROM process_status WHERE seen_at >= ? ORDER BY role, host", (cutoff,))
    ctx.db.execute("DELETE FROM process_status WHERE seen_at < ?", ((datetime.now(timezone.utc) - timedelta(days=2)).isoformat(),))
    procs = [{"process_id": r["process_id"], "role": r["role"], "host": r["host"], "seen_at": r["seen_at"], **loads(r["info_json"])} for r in rows]
    problems = []
    fps = {p["key_fingerprint"] for p in procs}
    if len(fps) > 1:
        problems.append("Los procesos usan claves de cifrado distintas: las claves guardadas desde Ajustes no se podrán leer en todos. "
                        "Define DV_ENCRYPTION_KEY en .env o comparte el volumen de datos entre API y workers.")
    dbs = {p["database"] for p in procs}
    if len(dbs) > 1:
        problems.append("Los procesos usan bases de datos distintas: revisa que todos montan el mismo volumen en /data.")
    workers = [p for p in procs if p["role"] == "worker"]
    if not workers:
        problems.append("No hay ningún worker activo en los últimos 5 minutos: las producciones no avanzarán.")
    for prov in PROVIDERS:
        seen = {bool(p["env_credentials"].get(prov)) for p in procs if prov in p.get("env_credentials", {})}
        if len(seen) > 1:
            problems.append(f"La variable de {PROVIDERS[prov][1]} solo llega a algunos contenedores: revisa env_file en docker-compose.")
    return {"processes": procs, "problems": problems, "consistent": not problems}
