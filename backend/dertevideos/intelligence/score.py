"""DerteScore (0–100) and economics. DerteScore is an *opportunity index*, a weighted
combination of evidence and stated judgements — it is NOT a probability of success.

Every component records where its value comes from:
  "datos"        computed from retrieved public data (YouTube Data API, Wikimedia)
  "estimación"   computed from DerteVideos' own cost model / library
  "IA"           qualitative judgement by Claude with a written justification
Components without data are excluded and their weight is redistributed (reported).
"""
from __future__ import annotations

import math
import statistics

DEFAULT_WEIGHTS = {
    "demand": 0.16, "competition": 0.12, "positioning": 0.10, "originality": 0.10, "retention": 0.10,
    "monetization": 0.10, "commercial": 0.08, "differentiation": 0.08, "cost": 0.08, "reuse": 0.08,
}
WEIGHT_RATIONALE = {
    "demand": "Sin demanda no hay audiencia posible: es el factor más determinante.",
    "competition": "La saturación reduce la probabilidad de aparecer en búsquedas y sugeridos.",
    "positioning": "Que canales pequeños logren buenos resultados indica que el algoritmo deja hueco a nuevos creadores.",
    "originality": "Un enfoque nuevo evita competir de frente con vídeos ya consolidados.",
    "retention": "La retención es la señal principal del sistema de recomendación de YouTube.",
    "monetization": "Condiciona el ingreso por visualización (RPM) de la temática e idioma.",
    "commercial": "Atractivo para patrocinios y público general más allá del anuncio.",
    "differentiation": "Capacidad de ofrecer algo que los vídeos existentes no cubren.",
    "cost": "Un coste bajo frente al presupuesto reduce el riesgo económico.",
    "reuse": "Reutilizar recursos de la biblioteca abarata y acelera la producción.",
}
LABELS = {"demand": "Demanda de audiencia", "competition": "Competencia (inversa)", "positioning": "Potencial de posicionamiento",
          "originality": "Originalidad", "retention": "Potencial de retención", "monetization": "Potencial de monetización",
          "commercial": "Atractivo comercial", "differentiation": "Diferenciación", "cost": "Coste de producción",
          "reuse": "Reutilización de recursos"}
RECOMMENDATIONS = [(80, "Producción altamente recomendable"), (65, "Producción recomendable"),
                   (50, "Producción viable con modificaciones"), (35, "Producción de riesgo elevado"), (0, "Producción no recomendable")]

# Stated assumptions (USD earned by the creator per 1,000 views), editable per user. Not data.
DEFAULT_RPM = {"es": {"low": 0.6, "mid": 1.5, "high": 3.0}, "en": {"low": 1.5, "mid": 4.0, "high": 8.0},
               "default": {"low": 0.5, "mid": 1.2, "high": 2.5}}
NICHE_RPM_MULT = {"historia": 1.0, "ciencia": 1.15, "tecnologia": 1.4, "finanzas": 2.0, "naturaleza": 0.95,
                  "misterio": 0.85, "biografia": 1.0, "geografia": 1.0, "entretenimiento": 0.8, "otro": 1.0}


def _log_scale(x: float, lo: float, hi: float) -> float:
    if x <= 0:
        return 0.0
    return max(0.0, min(100.0, (math.log10(x) - math.log10(lo)) / (math.log10(hi) - math.log10(lo)) * 100))


def components(*, comparables: list[dict], demand: dict, search_totals: list[int], qualitative: dict,
               cost_usd: float, budget_usd: float, reuse_matches: int, shots: int, rpm_mid: float, monetized: bool) -> dict:
    c: dict[str, dict] = {}
    views = [x["views"] for x in comparables if x.get("views") is not None]
    if views or demand.get("monthly_avg"):
        parts, why = [], []
        if views:
            med = statistics.median(views)
            parts.append(_log_scale(med, 300, 2_000_000)); why.append(f"mediana de {len(views)} vídeos similares: {int(med):,} visualizaciones".replace(",", "."))
        if demand.get("monthly_avg"):
            s = _log_scale(demand["monthly_avg"], 1_000, 1_000_000)
            if demand.get("trend_pct") is not None:
                s = max(0, min(100, s + max(-15, min(15, demand["trend_pct"] / 4))))
            parts.append(s); why.append(f"interés público (Wikipedia): {int(demand['monthly_avg']):,} vistas/mes".replace(",", ".")
                                        + (f", tendencia {demand['trend_pct']:+.0f}%" if demand.get("trend_pct") is not None else ""))
        c["demand"] = {"value": round(sum(parts) / len(parts)), "source": "datos", "why": "; ".join(why)}
    if comparables:
        big = [x for x in comparables if (x.get("channel_subscribers") or 0) >= 1_000_000]
        recent = [x for x in comparables if x.get("age_days") is not None and x["age_days"] <= 365]
        big_share, recent_share = len(big) / len(comparables), len(recent) / len(comparables)
        tot = max(search_totals) if search_totals else None
        sat = min(1.0, math.log10(tot) / 6) if tot else recent_share
        val = 100 - (big_share * 55 + recent_share * 25 + sat * 20)
        c["competition"] = {"value": round(max(0, min(100, val))), "source": "datos",
                            "why": f"{len(big)}/{len(comparables)} resultados de canales >1 M suscriptores; "
                                   f"{len(recent)} publicados en el último año" + (f"; ~{tot:,} resultados en YouTube (cifra aproximada de la API)".replace(",", ".") if tot else "")}
        small = [x for x in comparables if x.get("channel_subscribers") is not None and x["channel_subscribers"] < 100_000]
        if views:
            med = statistics.median(views)
            winners = [x for x in small if (x.get("views") or 0) >= med]
            c["positioning"] = {"value": round(min(100, 100 * len(winners) / max(1, len(comparables)) * 2.5)), "source": "datos",
                                "why": f"{len(winners)} vídeos de canales <100 k suscriptores superan la mediana del nicho"}
    for k in ("originality", "retention", "commercial", "differentiation"):
        q = qualitative.get(k)
        if q and q.get("score") is not None:
            c[k] = {"value": int(max(0, min(100, q["score"]))), "source": "IA", "why": q.get("reason", "")}
    if budget_usd > 0:
        ratio = cost_usd / budget_usd
        c["cost"] = {"value": round(max(0, min(100, (1 - ratio) / 0.7 * 100))), "source": "estimación",
                     "why": f"coste estimado {cost_usd:.2f} USD sobre presupuesto máximo {budget_usd:.2f} USD ({ratio:.0%})"}
    c["reuse"] = {"value": round(min(100, 100 * reuse_matches / max(1, shots * 0.3))), "source": "estimación",
                  "why": f"{reuse_matches} recursos de tu biblioteca encajan con la temática"}
    c["monetization"] = {"value": round(min(100, rpm_mid / 6 * 100) * (1 if monetized else 0.7)), "source": "estimación",
                         "why": f"RPM supuesto intermedio {rpm_mid:.2f} USD" + ("" if monetized else "; canal aún no monetizado")}
    return c


def score(comps: dict, weights: dict | None = None) -> dict:
    w = {**DEFAULT_WEIGHTS, **(weights or {})}
    present = {k: w[k] for k in comps if k in w and w[k] > 0}
    missing = [k for k in w if k not in comps and w[k] > 0]
    tot = sum(present.values()) or 1
    val = sum(comps[k]["value"] * present[k] / tot for k in present)
    rec = next(label for th, label in RECOMMENDATIONS if val >= th)
    return {"value": round(val), "recommendation": rec,
            "weights": {k: round(v / tot, 3) for k, v in present.items()},
            "excluded": [{"key": k, "label": LABELS[k], "reason": "sin datos disponibles; su peso se redistribuye"} for k in missing],
            "note": "Índice de oportunidad comercial ponderado. No es una probabilidad estadística de éxito."}


def economics(*, estimate: dict, preproduction_usd: float, analysis_usd: float, reuse_savings_usd: float,
              prediction: dict, rpm: dict, monetized: bool) -> dict:
    prod = float(estimate["total"])
    total = round(prod + preproduction_usd + analysis_usd - reuse_savings_usd, 2)
    out = {"production_estimate_usd": round(prod, 2), "lines": estimate["lines"], "preproduction_usd": round(preproduction_usd, 2),
           "analysis_usd": round(analysis_usd, 3), "reuse_savings_usd": round(reuse_savings_usd, 2), "total_usd": max(0.0, total),
           "rpm_usd": rpm, "monetized": monetized,
           "breakeven_views": {k: int(math.ceil(total / v * 1000)) if v > 0 else None for k, v in rpm.items()},
           "assumptions": ["RPM = ingresos del creador por cada 1.000 visualizaciones; valores supuestos y editables, no datos.",
                           "Costes según la tabla de precios configurable de DerteVideos."]}
    if not monetized:
        out["monetization_note"] = ("El canal no está monetizado: las visualizaciones previas a la monetización no generan ingresos "
                                    "publicitarios para el creador. Los ingresos se muestran como hipotéticos.")
    if prediction.get("sufficient"):
        v365 = prediction["v365"]
        scen = {}
        for name, views in v365.items():
            rpm_v = rpm["low" if name == "pessimistic" else "mid" if name == "intermediate" else "high"]
            revenue = views / 1000 * rpm_v
            scen[name] = {"views_365": views, "cost_per_1000_views_usd": round(total / views * 1000, 2) if views else None,
                          "revenue_365_usd": round(revenue, 2) if monetized else 0.0, "hypothetical_revenue_365_usd": round(revenue, 2),
                          "roi": round((revenue - total) / total, 2) if (monetized and total > 0) else None}
        out["scenarios"] = scen
    return out


def rpm_for(language: str, niche: str, overrides: dict | None = None) -> dict:
    base = {**DEFAULT_RPM, **(overrides or {})}
    tbl = base.get((language or "es")[:2], base["default"])
    m = NICHE_RPM_MULT.get(niche or "otro", 1.0)
    return {k: round(v * m, 2) for k, v in tbl.items()}
