"""Audience prediction engine — deterministic, transparent and calibratable.

Method (documented in every report):
1. Evidence: public statistics of comparable videos found with the YouTube Data API
   (views, age, channel subscribers), plus — when available — the user's own channel uploads.
2. Age normalisation: each comparable's current views are converted into an estimated
   365-day figure with an *accumulation profile* S(t) = fraction of first-year views reached
   at day t. S(t) is a stated, configurable hypothesis (not data) and is corrected over time
   by calibration against the user's real results.
3. Cohort: the prediction uses only channels comparable to the user's:
     · new channel  → comparables from small channels (< SMALL_CHANNEL_SUBS subscribers),
                       never large creators;
     · established → channels within ×0.2–×5 of the user's subscribers, scaled by views per
                       subscriber; blended with the channel's own recent uploads when known.
4. Scenarios: 25th / 50th / 75th percentile of the cohort's 365-day estimates (pessimistic /
   intermediate / optimistic), projected onto every horizon with S(t), then multiplied by the
   per-horizon calibration factor when enough real outcomes exist.
5. Sufficiency: fewer than MIN_COHORT comparables ⇒ no curve is produced and the report says so.
"""
from __future__ import annotations

import math
import statistics
from datetime import datetime, timezone

MODEL_VERSION = "dvi-1.0"
HORIZONS = [1, 2, 7, 15, 30, 60, 90, 180, 365]
# Hypothesis: share of first-year views reached at day t for evergreen documentary content on
# YouTube (front-loaded first week, long search/recommendation tail). Configurable via settings.
DEFAULT_PROFILE = {1: 0.08, 2: 0.13, 7: 0.27, 15: 0.38, 30: 0.50, 60: 0.63, 90: 0.71, 180: 0.85, 365: 1.0}
TAIL_GROWTH = 0.30           # hypothesis: views after year one grow ~30% per doubling of age
SMALL_CHANNEL_SUBS = 10_000
MIN_COHORT = 5
MIN_AGE_DAYS = 3             # videos younger than this are too noisy to normalise


def _interp(profile: dict[int, float], t: float) -> float:
    pts = sorted(profile.items())
    if t <= pts[0][0]:
        return pts[0][1] * t / pts[0][0]
    for (a, fa), (b, fb) in zip(pts, pts[1:]):
        if t <= b:
            # log-time interpolation matches the concave shape of cumulative views
            w = (math.log(t) - math.log(a)) / (math.log(b) - math.log(a))
            return fa + w * (fb - fa)
    return 1.0 + TAIL_GROWTH * math.log2(t / 365)


def age_days(published_at: str, now: datetime | None = None) -> float:
    now = now or datetime.now(timezone.utc)
    p = datetime.fromisoformat(published_at.replace("Z", "+00:00"))
    return max(0.0, (now - p).total_seconds() / 86400)


def to_365(views: int, age: float, profile: dict[int, float]) -> float:
    return views / max(1e-6, _interp(profile, max(age, 1)))


def percentile(xs: list[float], q: float) -> float:
    xs = sorted(xs)
    if len(xs) == 1:
        return xs[0]
    k = (len(xs) - 1) * q
    f, c = math.floor(k), math.ceil(k)
    return xs[f] + (xs[c] - xs[f]) * (k - f)


def build_cohort(comparables: list[dict], channel: dict, profile: dict[int, float]) -> tuple[list[dict], str]:
    """Select and normalise the comparables relevant to the user's channel size."""
    usable = [c for c in comparables if c.get("views") is not None and c.get("age_days", 0) >= MIN_AGE_DAYS]
    subs = channel.get("subscribers") or 0
    if channel.get("mode") == "consolidado" and subs >= 1000:
        lo, hi = subs * 0.2, subs * 5
        sel = [c for c in usable if c.get("channel_subscribers") and lo <= c["channel_subscribers"] <= hi]
        for c in sel:
            c["v365"] = to_365(c["views"], c["age_days"], profile) / c["channel_subscribers"] * subs
        rule = f"canales de {int(lo):,} a {int(hi):,} suscriptores, escalados por visualizaciones/suscriptor a {subs:,}".replace(",", ".")
    else:
        sel = [c for c in usable if c.get("channel_subscribers") is not None and c["channel_subscribers"] < SMALL_CHANNEL_SUBS]
        for c in sel:
            c["v365"] = to_365(c["views"], c["age_days"], profile)
        rule = f"solo canales pequeños (< {SMALL_CHANNEL_SUBS:,} suscriptores); no se extrapola desde grandes creadores".replace(",", ".")
    return sel, rule


def predict(comparables: list[dict], channel: dict, own_uploads: list[dict] | None = None,
            profile: dict[int, float] | None = None, calibration: dict[int, float] | None = None) -> dict:
    profile = {int(k): float(v) for k, v in (profile or DEFAULT_PROFILE).items()}
    calibration = calibration or {}
    cohort, rule = build_cohort([dict(c) for c in comparables], channel, profile)
    own = [o for o in (own_uploads or []) if o.get("views") is not None and o.get("age_days", 0) >= MIN_AGE_DAYS]
    for o in own:
        o["v365"] = to_365(o["views"], o["age_days"], profile)
    base = {"model_version": MODEL_VERSION, "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "cohort_rule": rule, "cohort_size": len(cohort), "own_uploads_used": len(own), "profile": profile,
            "calibration": {str(h): calibration.get(h, 1.0) for h in HORIZONS}}
    if len(cohort) < MIN_COHORT and len(own) < MIN_COHORT:
        return {**base, "sufficient": False, "curves": None,
                "reason": f"Datos insuficientes: {len(cohort)} vídeos comparables en la cohorte relevante"
                          f"{f' y {len(own)} vídeos propios' if own else ''} (mínimo {MIN_COHORT}). "
                          "No se genera una predicción numérica."}
    pools = []
    if len(cohort) >= MIN_COHORT:
        pools.append([c["v365"] for c in cohort])
    if len(own) >= MIN_COHORT:
        pools.append([o["v365"] for o in own])
    q = {}
    for name, p in (("pessimistic", 0.25), ("intermediate", 0.5), ("optimistic", 0.75)):
        vals = [percentile(pool, p) for pool in pools]
        q[name] = math.exp(sum(math.log(max(v, 1)) for v in vals) / len(vals))   # geometric blend
    curves = {name: [{"day": h, "views": int(round(v * _interp(profile, h) * calibration.get(h, 1.0)))} for h in HORIZONS]
              for name, v in q.items()}
    spread = math.log10(max(q["optimistic"], 1) / max(q["pessimistic"], 1))
    return {**base, "sufficient": True, "curves": curves, "v365": {k: int(v) for k, v in q.items()}, "spread_log10": round(spread, 3),
            "blend": "cohorte del nicho" + (" + vídeos propios del canal (media geométrica)" if len(pools) == 2 else "") if pools else ""}


def uncertainty(pred: dict, sources: dict, calibration_n: int = 0) -> dict:
    """Confidence 0–1 with explicit reasons. Never hides missing data."""
    reasons, c = [], 1.0
    if not pred.get("sufficient"):
        return {"confidence": 0.0, "level": "sin predicción", "reasons": [pred.get("reason", "datos insuficientes")]}
    n = pred["cohort_size"] + pred.get("own_uploads_used", 0)
    if n < 10:
        c *= 0.6; reasons.append(f"muestra pequeña ({n} vídeos)")
    elif n < 20:
        c *= 0.8; reasons.append(f"muestra moderada ({n} vídeos)")
    sp = pred.get("spread_log10", 0)
    if sp > 1.0:
        c *= 0.6; reasons.append(f"gran dispersión entre escenarios (×{10 ** sp:.0f})")
    elif sp > 0.6:
        c *= 0.8; reasons.append(f"dispersión notable entre escenarios (×{10 ** sp:.1f})")
    for k, v in sources.items():
        if not v.get("ok"):
            c *= 0.85; reasons.append(f"fuente no disponible: {v.get('label', k)}")
    if not pred.get("own_uploads_used"):
        c *= 0.85; reasons.append("sin historial propio del canal")
    level = "baja" if c < 0.4 else "media" if c < 0.7 else "alta"
    return {"confidence": round(c, 2), "level": level, "reasons": reasons, "calibrated_with": calibration_n}
