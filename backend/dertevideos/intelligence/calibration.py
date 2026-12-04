"""Prediction vs reality. Statistical calibration only once enough real outcomes exist —
no simulated learning.

For each horizon h with at least MIN_SAMPLES (prediction, outcome) pairs from the user's own
published videos:
  factor_h   = median(actual / intermediate), clipped to [0.2, 5]  → multiplies future predictions
  coverage_h = share of outcomes inside [pessimistic, optimistic]  (target ≈ 50%)
  error_h    = median |log10(actual / intermediate)|               (0.3 ≈ off by ×2)
Improvement is reported only with ≥ 2·MIN_SAMPLES pairs: error of the most recent half vs the oldest.
"""
from __future__ import annotations

import math
import statistics

from .predict import HORIZONS

MIN_SAMPLES = 5


def pairs(db, owner_id: str) -> list[dict]:
    """Prediction/outcome pairs at standard horizons (latest outcome per production and horizon)."""
    return db.all(
        "SELECT p.production_id, p.horizon_days, p.pessimistic, p.intermediate, p.optimistic, p.calibration_factor, "
        "       p.created_at AS predicted_at, o.views AS actual, o.fetched_at "
        "FROM predictions p JOIN video_outcomes o ON o.production_id=p.production_id AND o.horizon_days=p.horizon_days "
        "WHERE p.owner_id=? AND o.views IS NOT NULL AND p.analysis_id = ("
        "   SELECT a.id FROM market_analyses a WHERE a.production_id=p.production_id AND a.decision='approved' "
        "   ORDER BY a.created_at DESC LIMIT 1) "
        "AND o.fetched_at = (SELECT MAX(o2.fetched_at) FROM video_outcomes o2 WHERE o2.production_id=o.production_id "
        "                    AND o2.horizon_days=o.horizon_days) "
        "ORDER BY o.fetched_at", (owner_id,))


def report(db, owner_id: str) -> dict:
    rows = pairs(db, owner_id)
    by_h: dict[int, list[dict]] = {}
    for r in rows:
        by_h.setdefault(r["horizon_days"], []).append(r)
    out = {"min_samples": MIN_SAMPLES, "horizons": {}, "factors": {}, "total_pairs": len(rows)}
    for h in HORIZONS:
        rs = by_h.get(h, [])
        entry = {"n": len(rs)}
        if rs:
            # compare against the *uncalibrated* intermediate so factors don't compound
            ratios = [r["actual"] / max(1.0, r["intermediate"] / (r["calibration_factor"] or 1)) for r in rs]
            errs = [abs(math.log10(max(r["actual"], 1) / max(r["intermediate"], 1))) for r in rs]
            cover = [r["pessimistic"] <= r["actual"] <= r["optimistic"] for r in rs]
            entry.update({"median_ratio": round(statistics.median(ratios), 3), "median_abs_log10_error": round(statistics.median(errs), 3),
                          "coverage": round(sum(cover) / len(cover), 2)})
            if len(rs) >= MIN_SAMPLES:
                out["factors"][h] = round(min(5.0, max(0.2, statistics.median(ratios))), 3)
            if len(rs) >= 2 * MIN_SAMPLES:
                half = len(errs) // 2
                old, new = statistics.median(errs[:half]), statistics.median(errs[half:])
                entry["improving"] = new < old
                entry["error_trend"] = {"older": round(old, 3), "recent": round(new, 3)}
        out["horizons"][h] = entry
    out["status"] = ("calibrado" if out["factors"] else
                     f"sin calibración: hacen falta {MIN_SAMPLES} resultados reales por horizonte (hay {max((e['n'] for e in out['horizons'].values()), default=0)})")
    return out


def factors(db, owner_id: str) -> dict[int, float]:
    return {int(k): v for k, v in report(db, owner_id)["factors"].items()}
