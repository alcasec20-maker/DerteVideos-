"""Cost estimation and budget guard.

All unit prices are ASSUMPTIONS stored in one table and overridable via the
DV_PRICE_TABLE_JSON environment variable. They must be reviewed against the
providers' current pricing pages before billing anyone (see COST_ESTIMATES.md).
"""
from __future__ import annotations

import json
import os

DEFAULT_PRICES = {
    "llm_input_per_mtok": 3.00,       # USD per million input tokens (orchestration model)
    "llm_output_per_mtok": 15.00,     # USD per million output tokens
    "tts_per_1k_chars": 0.015,        # USD per 1,000 characters of narration
    "cpu_vcpu_hour": 0.045,           # USD per vCPU-hour (render workers)
    "gpu_hour": 0.80,                 # USD per GPU-hour (future GPU workers)
    "storage_gb_month": 0.023,        # USD per GB-month object storage
    "egress_gb": 0.09,                # USD per GB downloaded
    "llm_heavy_input_per_mtok": 5.00,   # heavy model (script/director)
    "llm_heavy_output_per_mtok": 25.00,
    "elevenlabs_per_1k_chars": 0.20,
    "asr_per_minute": 0.006,
    "image_gen_each": 0.08,
    "video_gen_per_second": 0.05,
    "eur_usd": 1.08,
    "monthly_budget_eur": 150.0,        # DV_MONTHLY_BUDGET_EUR overrides
    "productions_per_month": 4.0,
}


def monthly_budget_usd() -> float:
    p = prices()
    eur = float(os.environ.get("DV_MONTHLY_BUDGET_EUR", p["monthly_budget_eur"]))
    return eur * p["eur_usd"]


def default_production_budget_usd() -> float:
    return round(monthly_budget_usd() / max(1.0, float(os.environ.get("DV_PRODUCTIONS_PER_MONTH", prices()["productions_per_month"]))), 2)


def llm_cost(model: str, tin: int, tout: int) -> float:
    p = prices()
    heavy = "opus" in model
    return round(tin / 1e6 * p["llm_heavy_input_per_mtok" if heavy else "llm_input_per_mtok"]
                 + tout / 1e6 * p["llm_heavy_output_per_mtok" if heavy else "llm_output_per_mtok"], 6)

# vCPU-seconds of x264 'veryfast' encode per second of output (measured order of
# magnitude on 4 vCPU; refine with real telemetry from cost_entries 'actual').
RENDER_CPU_FACTOR = {"proxy": 1.0, "720p": 2.0, "1080p": 4.0, "4k": 16.0}
FPS_FACTOR = {24: 0.8, 25: 0.85, 30: 1.0, 50: 1.65, 60: 2.0}
BITRATE_MBPS = {"720p": 4, "1080p": 9, "4k": 35, "proxy": 1.5}


def prices() -> dict:
    p = dict(DEFAULT_PRICES)
    raw = os.environ.get("DV_PRICE_TABLE_JSON")
    if raw:
        p.update({k: float(v) for k, v in json.loads(raw).items() if k in p})
    return p


def estimate_render(duration_s: float, resolution: str, fps: int, versions: int = 1) -> dict:
    p = prices()
    vcpu_s = duration_s * RENDER_CPU_FACTOR.get(resolution, 4.0) * FPS_FACTOR.get(fps, 1.0) * versions
    size_gb = duration_s * BITRATE_MBPS.get(resolution, 9) / 8 / 1024 * versions
    return {
        "render_cpu": round(vcpu_s / 3600 * p["cpu_vcpu_hour"], 4),
        "storage": round(size_gb * p["storage_gb_month"], 4),
        "egress": round(size_gb * p["egress_gb"], 4),
        "_detail": {"vcpu_seconds": round(vcpu_s, 1), "output_gb": round(size_gb, 3), "versions": versions},
    }


def estimate_llm(input_tokens: int, output_tokens: int) -> float:
    p = prices()
    return round(input_tokens / 1e6 * p["llm_input_per_mtok"] + output_tokens / 1e6 * p["llm_output_per_mtok"], 4)


def estimate_tts(chars: int) -> float:
    return round(chars / 1000 * prices()["tts_per_1k_chars"], 4)


def estimate_production(req: dict, *, uses_llm: bool) -> dict:
    duration = req.get("duration_s") or 30
    versions = max(1, len(req.get("platforms") or []))
    lines = estimate_render(duration, req.get("resolution", "1080p"), req.get("fps", 30), versions)
    detail = lines.pop("_detail")
    if uses_llm:
        lines["llm"] = estimate_llm(4000, 3500)
    if req.get("narration"):
        # ~15 characters per second of Spanish narration
        lines["tts"] = estimate_tts(int(duration * 15))
    total = round(sum(lines.values()), 4)
    return {"currency": "USD", "lines": lines, "total": total, "detail": detail,
            "note": "Estimación con precios configurables; no incluye licencias de stock ni generación de vídeo IA (fases 3–4)."}


class BudgetExceeded(Exception):
    pass


def guard(estimate_total: float, budget: float, spent: float = 0.0) -> None:
    if spent + estimate_total > budget + 1e-9:
        raise BudgetExceeded(
            f"El trabajo costaría ~{estimate_total:.4f} USD y el proyecto ya lleva {spent:.4f} USD de un presupuesto de {budget:.2f} USD")
