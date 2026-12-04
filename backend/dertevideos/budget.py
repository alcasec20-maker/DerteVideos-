"""User-editable budgets: monthly, per production and per provider (per production),
plus concurrency-safe reservations for in-flight paid calls."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from .db import dumps, loads, new_id, now_iso
from .planner import costs

DEFAULT_PROVIDER_CAPS_EUR = {"anthropic": 8.0, "openai": 7.0, "elevenlabs": 8.0, "runway": 12.0, "render": 2.0}
PROVIDER_GROUP = {"anthropic": "anthropic", "openai": "openai", "openai_image": "openai", "openai_asr": "openai",
                  "openai_vision": "openai", "openai_embeddings": "openai", "elevenlabs": "elevenlabs", "runway": "runway",
                  "render_cpu": "render"}


def group(provider: str | None) -> str | None:
    return PROVIDER_GROUP.get(provider or "", provider)


def get_settings(ctx, user_id: str) -> dict:
    r = ctx.db.one("SELECT * FROM budget_settings WHERE user_id=?", (user_id,))
    caps = {**DEFAULT_PROVIDER_CAPS_EUR, **(loads(r["provider_caps_json"]) if r else {})}
    return {"monthly_eur": r["monthly_eur"] if r else float(costs.prices()["monthly_budget_eur"]),
            "per_production_eur": r["per_production_eur"] if r else 35.0,
            "provider_caps_eur": caps,
            "allow_video_generation": bool(r["allow_video_generation"]) if r else True,
            "preproduction_eur": (r["preproduction_eur"] if r and "preproduction_eur" in r.keys() else 2.0) if r else 2.0,
            "eur_usd": costs.prices()["eur_usd"]}


def save_settings(ctx, user_id: str, d: dict) -> dict:
    cur = get_settings(ctx, user_id)
    monthly = float(d.get("monthly_eur", cur["monthly_eur"]))
    per = float(d.get("per_production_eur", cur["per_production_eur"]))
    if not (0 < monthly <= 100000 and 0 < per <= monthly):
        raise ValueError("Presupuestos inválidos: el de producción debe ser positivo y no superar el mensual")
    caps = {**cur["provider_caps_eur"]}
    for k, v in (d.get("provider_caps_eur") or {}).items():
        if k in DEFAULT_PROVIDER_CAPS_EUR:
            v = float(v)
            if not 0 <= v <= per:
                raise ValueError(f"Límite de {k} fuera de rango (0–{per} €)")
            caps[k] = v
    allow = bool(d.get("allow_video_generation", cur["allow_video_generation"]))
    pre = float(d["preproduction_eur"]) if "preproduction_eur" in d else min(cur["preproduction_eur"], per)
    if not 0 <= pre <= per:
        raise ValueError(f"Presupuesto de preproducción fuera de rango (0–{per} €)")
    ctx.db.execute("INSERT INTO budget_settings (user_id, monthly_eur, per_production_eur, provider_caps_json, allow_video_generation, updated_at) "
                   "VALUES (?,?,?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET monthly_eur=excluded.monthly_eur, "
                   "per_production_eur=excluded.per_production_eur, provider_caps_json=excluded.provider_caps_json, "
                   "allow_video_generation=excluded.allow_video_generation, updated_at=excluded.updated_at",
                   (user_id, monthly, per, dumps(caps), int(allow), now_iso()))
    ctx.db.execute("UPDATE budget_settings SET preproduction_eur=? WHERE user_id=?", (pre, user_id))
    return get_settings(ctx, user_id)


def month_start() -> str:
    return now_iso()[:7]


def owner_month_committed(c, owner_id: str) -> float:
    spent = c.execute("SELECT COALESCE(SUM(c.amount_usd),0) FROM cost_entries c JOIN productions p ON p.id=c.production_id "
                      "WHERE p.owner_id=? AND c.kind='actual' AND substr(c.created_at,1,7)=?", (owner_id, month_start())).fetchone()[0]
    resv = c.execute("SELECT COALESCE(SUM(amount_usd),0) FROM budget_reservations WHERE owner_id=?", (owner_id,)).fetchone()[0]
    return float(spent) + float(resv)


def cleanup_stale(c, hours: float = 3) -> None:
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat(timespec="milliseconds")
    c.execute("DELETE FROM budget_reservations WHERE created_at < ?", (cutoff,))


def reserve(ctx, *, owner_id: str, production_id: str, agent: str, provider: str, amount: float,
            production_budget: float, agent_cap: float) -> tuple[str | None, str]:
    """Atomically check every limit (counting other reservations) and reserve.
    Returns (reservation_id, "") or (None, reason)."""
    st = get_settings(ctx, owner_id)
    fx = st["eur_usd"]
    g = group(provider)
    with ctx.db.tx() as c:
        cleanup_stale(c)
        prod_spent = c.execute("SELECT COALESCE(SUM(amount_usd),0) FROM cost_entries WHERE production_id=? AND kind='actual'",
                               (production_id,)).fetchone()[0]
        prod_resv = c.execute("SELECT COALESCE(SUM(amount_usd),0) FROM budget_reservations WHERE production_id=?",
                              (production_id,)).fetchone()[0]
        if prod_spent + prod_resv + amount > production_budget + 1e-9:
            return None, f"presupuesto de la producción ({production_budget:.2f} USD)"
        ag = c.execute("SELECT COALESCE(SUM(amount_usd),0) FROM cost_entries WHERE production_id=? AND kind='actual' AND agent=?",
                       (production_id, agent)).fetchone()[0]
        ag += c.execute("SELECT COALESCE(SUM(amount_usd),0) FROM budget_reservations WHERE production_id=? AND agent=?",
                        (production_id, agent)).fetchone()[0]
        if ag + amount > agent_cap + 1e-9:
            return None, f"límite del agente {agent} ({agent_cap:.2f} USD)"
        cap_eur = st["provider_caps_eur"].get(g)
        if cap_eur is not None:
            members = [k for k, v in PROVIDER_GROUP.items() if v == g] or [g]
            marks = ",".join("?" * len(members))
            pv = c.execute(f"SELECT COALESCE(SUM(amount_usd),0) FROM cost_entries WHERE production_id=? AND kind='actual' "
                           f"AND provider IN ({marks})", (production_id, *members)).fetchone()[0]
            pv += c.execute(f"SELECT COALESCE(SUM(amount_usd),0) FROM budget_reservations WHERE production_id=? AND provider IN ({marks})",
                            (production_id, *members)).fetchone()[0]
            if pv + amount > cap_eur * fx + 1e-9:
                return None, f"límite del proveedor {g} ({cap_eur:.2f} € por producción)"
        if owner_month_committed(c, owner_id) + amount > st["monthly_eur"] * fx + 1e-9:
            return None, f"presupuesto mensual ({st['monthly_eur']:.0f} €)"
        rid = new_id("rsv_")
        c.execute("INSERT INTO budget_reservations (id, owner_id, production_id, agent, provider, amount_usd, created_at) VALUES (?,?,?,?,?,?,?)",
                  (rid, owner_id, production_id, agent, provider, amount, now_iso()))
    return rid, ""


def release(ctx, rid: str | None) -> None:
    if rid:
        ctx.db.execute("DELETE FROM budget_reservations WHERE id=?", (rid,))


def month_summary(ctx, owner_id: str) -> dict:
    st = get_settings(ctx, owner_id)
    c = ctx.db.conn
    spent = c.execute("SELECT COALESCE(SUM(c.amount_usd),0) FROM cost_entries c JOIN productions p ON p.id=c.production_id "
                      "WHERE p.owner_id=? AND c.kind='actual' AND substr(c.created_at,1,7)=?", (owner_id, month_start())).fetchone()[0]
    resv = c.execute("SELECT COALESCE(SUM(amount_usd),0) FROM budget_reservations WHERE owner_id=?", (owner_id,)).fetchone()[0]
    by_provider = {}
    for r in ctx.db.all("SELECT c.provider, SUM(c.amount_usd) s FROM cost_entries c JOIN productions p ON p.id=c.production_id "
                        "WHERE p.owner_id=? AND c.kind='actual' AND substr(c.created_at,1,7)=? GROUP BY c.provider", (owner_id, month_start())):
        g = group(r["provider"]) or "otros"
        by_provider[g] = round(by_provider.get(g, 0) + r["s"], 4)
    return {**st, "month": month_start(), "spent_usd": round(spent, 4), "reserved_usd": round(resv, 4),
            "spent_eur": round(spent / st["eur_usd"], 2), "remaining_eur": round(st["monthly_eur"] - (spent + resv) / st["eur_usd"], 2),
            "by_provider_usd": by_provider}
