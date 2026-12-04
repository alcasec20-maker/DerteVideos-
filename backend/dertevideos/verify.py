"""Production verification — run inside a container:  python -m dertevideos.verify [--offline] [--process-only]

Real checks (no mocks), never printing secrets:
  * build/commit, data dir, database, encryption-key fingerprint and where each key comes from;
  * which credential variables reach THIS container (names only);
  * per user: how each provider resolves (saved in Ajustes / environment / stored-but-unreadable) and a real
    connectivity check classified as ok / invalid_key / insufficient_credit / rate_limited / connection_error;
  * Production Director agent (Anthropic Managed Agents) and Blender self-test;
  * which pipeline stages would be blocked and exactly by which missing credential.
Exit code 1 if any user cannot run the market analysis (Claude missing/invalid)."""
from __future__ import annotations

import json
import sys

from . import diagnostics
from .credentials import Credentials
from .db import now_iso
from .services import build_context

NEEDS = {
    "market_analysis": ["anthropic"],
    "production (narración)": ["elevenlabs|openai"],
    "imágenes generadas / bocetos": ["openai"],
    "vídeo IA (opcional)": ["runway"],
    "stock (opcional)": ["pixabay|pexels"],
    "competencia YouTube (opcional)": ["youtube"],
}


def _sanitize(d):
    s = json.dumps(d, ensure_ascii=False, default=str)
    import re
    s = re.sub(r"\b((?:sk|rk|pk)[-_][A-Za-z0-9]{3})[A-Za-z0-9_\-]{12,}", r"\1…", s)     # defence in depth: no key-like strings
    return json.loads(s)


def main(argv=None) -> int:
    argv = argv or sys.argv[1:]
    offline = "--offline" in argv
    ctx = build_context()
    proc = diagnostics.snapshot(ctx, "verify")
    diagnostics.report(ctx, "verify")
    from . import version
    out = {"at": now_iso(), "version": version.sha(), "process": {k: proc[k] for k in (
        "data_dir", "database", "db_exists", "key_fingerprint", "key_sources", "env_credentials", "blender", "env_mode")}}
    if "--process-only" in argv:
        print(json.dumps(_sanitize(out), ensure_ascii=False, indent=1))
        return 0
    from .providers.check import check_one
    from .agents import director_agent
    rc = 0
    users = ctx.db.all("SELECT id, email FROM users ORDER BY created_at")
    out["users"] = []
    cache: dict[str, dict] = {}
    for u in users:
        c = Credentials(ctx.db, ctx.secrets, u["id"])
        entry = {"user": u["email"][:2] + "…" + u["email"].split("@")[-1], "providers": {}, "stages": {}}
        for p in ("anthropic", "openai", "elevenlabs", "pixabay", "runway", "youtube", "pexels"):
            inf = c.info(p)
            key = c.get(p)
            row = {"configured": inf["configured"], "source": inf.get("source"), "env_var": inf.get("env_var"),
                   "stored_in_ajustes": inf.get("stored"), "stored_unreadable": inf.get("stored_unreadable")}
            if key and not offline:
                if key not in cache:                                   # same key for several users: check once
                    cache[key] = check_one(p, key)
                r = cache[key]
                row.update({"check": r.get("status"), "detail": r.get("error") if not r.get("ok") else None})
            entry["providers"][p] = row
        ok = lambda p: entry["providers"][p]["configured"] and entry["providers"][p].get("check", "ok") == "ok"  # noqa: E731
        for stage, reqs in NEEDS.items():
            missing = [r for r in reqs if not any(ok(x) for x in r.split("|"))]
            entry["stages"][stage] = "ok" if not missing else "falta: " + ", ".join(
                f"{r} ({'; '.join(_why(entry['providers'][x]) for x in r.split('|'))})" for r in missing)
        if entry["stages"]["market_analysis"] != "ok":
            rc = 1
        d = director_agent.get_settings(ctx, u["id"])
        entry["director"] = {"agent_id": d["agent_id"] or None, "enabled": d["enabled"]}
        if d["agent_id"] and not offline and ok("anthropic"):
            v = director_agent.verify(ctx, u["id"])
            entry["director"].update({k: v.get(k) for k in ("status", "name", "model", "environment_id", "error")})
        out["users"].append(entry)
    if not offline:
        from .media.blender import engine
        out["blender"] = engine.selftest()
    print(json.dumps(_sanitize(out), ensure_ascii=False, indent=1))
    return rc


def _why(row: dict) -> str:
    if row.get("stored_unreadable") and not row["configured"]:
        return "guardada en Ajustes pero ilegible con la clave de cifrado actual: vuelve a guardarla"
    if not row["configured"]:
        return "no está en Ajustes ni llega como variable de entorno a este contenedor"
    return {"invalid_key": "clave rechazada por el proveedor", "insufficient_credit": "sin saldo o cuota",
            "connection_error": "sin conexión con el proveedor", "rate_limited": "límite de peticiones"}.get(row.get("check"), row.get("check") or "error")


if __name__ == "__main__":
    sys.exit(main())
