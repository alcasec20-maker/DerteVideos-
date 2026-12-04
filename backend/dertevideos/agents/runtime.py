"""Agent runtime: providers, budgets per production/agent/provider, cost ledger,
shared memory, working directories."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from ..credentials import Credentials
from ..db import dumps, loads, new_id, now_iso
from ..planner import costs
from ..providers.generation import available_generators
from ..providers.llm import ClaudeLLM, LLM, compact
from ..providers.media_sources import build_sources
from ..providers.tts import OpenAIAligner, available_tts

# Default share of the production budget each agent may spend.
AGENT_BUDGET_SHARE = {
    "director": 0.04, "researcher": 0.06, "scriptwriter": 0.08, "retention": 0.04, "cinematographer": 0.06,
    "qc": 0.05, "narrator": 0.15, "assets": 0.05, "generator": 0.45, "animator": 0.02, "sound": 0.05,
    "editor": 0.08, "delivery": 0.02,
}

AGENT_LABELS = {
    "intelligence": "Derte Intelligence", "art_director": "Dirección artística",
    "director": "01 Director General", "researcher": "02 Investigador", "scriptwriter": "03 Guionista",
    "cinematographer": "04 Director cinematográfico", "assets": "05 Recursos audiovisuales", "generator": "06 Generador IA",
    "animator": "07 Animación y 3D", "narrator": "08 Narrador", "sound": "09 Música y sonido", "editor": "10 Editor",
    "retention": "11 Retención y narrativa", "qc": "12 Control de calidad", "delivery": "Entrega",
}


class BlockerError(Exception):
    """Production needs the user: credentials, rights or budget authorisation."""

    def __init__(self, kind: str, message: str, **detail):
        super().__init__(message)
        self.kind, self.message, self.detail = kind, message, detail


@dataclass
class Providers:
    llm: LLM | None
    tts: dict
    aligner: object | None
    sources: list
    generators: dict
    notes: list[str] = field(default_factory=list)
    openai: object | None = None


# Tests can replace provider construction (never used in production code paths).
PROVIDER_FACTORY: Callable[[Credentials], Providers] | None = None


def build_providers(creds: Credentials) -> Providers:
    if PROVIDER_FACTORY:
        return PROVIDER_FACTORY(creds)
    llm = ClaudeLLM(creds.get("anthropic")) if creds.has("anthropic") else None
    from ..providers.openai_suite import OpenAISuite
    return Providers(llm=llm, tts=available_tts(creds), aligner=OpenAIAligner(creds.get("openai")) if creds.has("openai") else None,
                     sources=build_sources(creds), generators=available_generators(creds),
                     openai=OpenAISuite(creds.get("openai")) if creds.has("openai") else None)


class Runtime:
    def __init__(self, ctx, production_id: str):
        self.ctx = ctx
        self.pid = production_id
        self.prod = ctx.db.one("SELECT * FROM productions WHERE id=?", (production_id,))
        if not self.prod:
            raise KeyError(production_id)
        self.spec = loads(self.prod["spec_json"])
        self.owner = self.prod["owner_id"]
        self.project_id = self.prod["project_id"]
        self.creds = Credentials(ctx.db, ctx.secrets, self.owner)
        self._providers: Providers | None = None

    @property
    def providers(self) -> Providers:
        if self._providers is None:
            self._providers = build_providers(self.creds)
        return self._providers

    @property
    def settings(self) -> dict:
        return self.spec.get("settings", {})

    def workdir(self, *parts: str) -> Path:
        p = self.ctx.settings.work_dir / "productions" / self.pid
        for x in parts:
            p = p / x
        p.mkdir(parents=True, exist_ok=True)
        return p

    # ---------------- memory
    def task_output(self, key: str) -> dict:
        r = self.ctx.db.one("SELECT output_json FROM production_tasks WHERE production_id=? AND key=?", (self.pid, key))
        return loads(r["output_json"]) if r else {}

    def note(self, kind: str, message: str, scene: int | None = None) -> None:
        """Append a quality note (downgrade, warning) visible in the final report."""
        from ..providers.check import redact
        message = redact(message)
        self.ctx.db.execute(
            "UPDATE productions SET state_json=json_insert(state_json, '$.notes[#]', json(?)), updated_at=? WHERE id=?",
            (dumps({"kind": kind, "message": message, "scene": scene, "at": now_iso()}), now_iso(), self.pid))

    def set_state(self, key: str, value) -> None:
        self.ctx.db.execute("UPDATE productions SET state_json=json_set(state_json, ?, json(?)), updated_at=? WHERE id=?",
                            (f"$.{key}", dumps(value), now_iso(), self.pid))

    def state(self) -> dict:
        r = self.ctx.db.one("SELECT state_json FROM productions WHERE id=?", (self.pid,))
        return loads(r["state_json"]) if r else {}

    # ---------------- budget
    @property
    def budget(self) -> float:
        return float(self.ctx.db.one("SELECT budget_usd FROM productions WHERE id=?", (self.pid,))["budget_usd"])

    def spent(self, agent: str | None = None, provider: str | None = None) -> float:
        sql, params = "SELECT COALESCE(SUM(amount_usd),0) s FROM cost_entries WHERE production_id=? AND kind='actual'", [self.pid]
        if agent:
            sql += " AND agent=?"; params.append(agent)
        if provider:
            sql += " AND provider=?"; params.append(provider)
        return float(self.ctx.db.one(sql, tuple(params))["s"])

    def agent_cap(self, agent: str) -> float:
        if agent == "intelligence":     # independent, configurable market-analysis budget
            from .. import budget as bmod
            from . import market
            fx = bmod.get_settings(self.ctx, self.owner)["eur_usd"]
            return min(self.budget, market.get_settings(self.ctx, self.owner)["analysis_eur"] * fx)
        if agent == "art_director":     # independent, configurable pre-production budget
            from .. import budget as bmod
            st = bmod.get_settings(self.ctx, self.owner)
            return min(self.budget, st.get("preproduction_eur", 2.0) * st["eur_usd"])
        share = self.spec.get("budget_shares", {}).get(agent, AGENT_BUDGET_SHARE.get(agent, 0.05))
        return self.budget * share

    def reserve(self, agent: str, provider: str, estimate: float) -> tuple[str | None, str]:
        """Concurrency-safe reservation against production, agent, provider (per production) and monthly limits."""
        from .. import budget
        return budget.reserve(self.ctx, owner_id=self.owner, production_id=self.pid, agent=agent, provider=provider,
                              amount=estimate, production_budget=self.budget, agent_cap=self.agent_cap(agent))

    def can_spend(self, agent: str, estimate: float, provider: str = "") -> tuple[bool, str]:
        rid, why = self.reserve(agent, provider, estimate)
        from .. import budget
        budget.release(self.ctx, rid)
        return rid is not None, why

    def require_budget(self, agent: str, estimate: float, what: str, provider: str = "") -> str:
        """Reserve or block the production asking the user to authorise more budget. Returns reservation id."""
        rid, why = self.reserve(agent, provider, estimate)
        if rid is None:
            raise BlockerError("budget", f"{what} costaría ~{estimate:.2f} USD y se superaría el {why}. Autoriza más presupuesto.",
                               agent=agent, estimate=estimate)
        return rid

    def charge(self, agent: str, provider: str, category: str, amount: float, *, scene: int | None = None,
               tokens_in: int | None = None, tokens_out: int | None = None, task_id: str | None = None,
               reservation: str | None = None, **detail) -> None:
        from .. import budget
        budget.release(self.ctx, reservation)
        self.ctx.db.insert("cost_entries", {
            "id": new_id(), "project_id": self.project_id, "job_id": None, "category": category, "kind": "actual",
            "amount_usd": round(amount, 6), "detail_json": dumps(detail), "created_at": now_iso(), "production_id": self.pid,
            "agent": agent, "provider": provider, "scene": scene, "tokens_in": tokens_in, "tokens_out": tokens_out})
        if task_id:
            self.ctx.db.execute("UPDATE production_tasks SET cost_usd=cost_usd+? WHERE id=?", (amount, task_id))

    # ---------------- OpenAI helpers (embeddings + vision), always budget-aware
    def semantic(self, text: str, agent: str = "assets"):
        suite = self.providers.openai
        if not suite or not text.strip():
            return None
        from .. import library
        from ..providers.openai_suite import PRICE
        try:
            def fn(texts):
                vecs, model, toks = suite.embed(texts)
                self.charge(agent, "openai_embeddings", "embeddings", toks / 1e6 * PRICE["embedding_per_mtok"], tokens_in=toks)
                return vecs, model
            library.ensure_embeddings(self.ctx, self.owner, fn)
            vecs, _, toks = suite.embed([text])
            self.charge(agent, "openai_embeddings", "embeddings", toks / 1e6 * PRICE["embedding_per_mtok"], tokens_in=toks)
            return vecs[0]
        except Exception as e:  # noqa: BLE001
            if not self.state().get("embed_error_noted"):
                self.set_state("embed_error_noted", True)
                self.note("provider", f"Embeddings no disponibles; búsqueda léxica ({type(e).__name__})")
            return None

    def vision(self, frames, query: str, agent: str = "assets", scene: int | None = None) -> dict | None:
        suite = self.providers.openai
        if not suite or not frames:
            return None
        from ..providers.openai_suite import PRICE
        rid, _ = self.reserve(agent, "openai_vision", PRICE["vision_call"])
        if not rid:
            return None
        try:
            out = suite.catalogue(frames, query)
        except Exception as e:  # noqa: BLE001
            from .. import budget
            budget.release(self.ctx, rid)
            if not self.state().get("vision_error_noted"):
                self.set_state("vision_error_noted", True)
                self.note("provider", f"Análisis visual no disponible ({type(e).__name__})", scene)
            return None
        self.charge(agent, "openai_vision", "vision", PRICE["vision_call"], scene=scene, reservation=rid)
        return out

    # ---------------- LLM
    def event(self, type_: str, message: str = "", *, scene: int | None = None, agent: str | None = None, **data) -> None:
        """Real production event, streamed to the Live Studio (SSE)."""
        from ..providers.check import redact
        self.ctx.db.insert("production_events", {"production_id": self.pid, "type": type_, "scene": scene, "agent": agent,
                                                 "message": redact(message)[:500], "data_json": dumps(data), "created_at": now_iso()})

    def llm(self, agent: str, *, system: str, prompt: str | dict, schema: dict, tool: str, heavy: bool = False,
            max_tokens: int = 8000, task_id: str | None = None, images: list | None = None) -> dict:
        llm = self.providers.llm
        if llm is None:
            raise BlockerError("credentials", "Falta la clave de Claude (ANTHROPIC_API_KEY) para los agentes creativos.",
                               provider="anthropic")
        text = prompt if isinstance(prompt, str) else compact(prompt)
        model_hint = "opus" if heavy else "sonnet"
        est = costs.llm_cost(model_hint, len(text) // 3 + len(system) // 3, int(max_tokens * 0.6))
        rid = self.require_budget(agent, est, f"La llamada de {AGENT_LABELS.get(agent, agent)}", provider=llm.name)
        try:
            kw = {"images": images} if images else {}
            data, usage = llm.structured(system=system, prompt=text, schema=schema, tool=tool, heavy=heavy, max_tokens=max_tokens, **kw)
        except BaseException:
            from .. import budget
            budget.release(self.ctx, rid)
            raise
        self.charge(agent, llm.name, "llm", costs.llm_cost(usage.model, usage.input_tokens, usage.output_tokens),
                    tokens_in=usage.input_tokens, tokens_out=usage.output_tokens, task_id=task_id, model=usage.model, reservation=rid)
        return data


def availability(creds: Credentials, providers: Providers | None = None) -> dict:
    p = providers or build_providers(creds)
    return {"llm": p.llm is not None, "tts": sorted(p.tts), "aligner": p.aligner is not None,
            "sources": [s.name for s in p.sources], "generators": sorted(p.generators),
            "openai_services": ["embeddings", "vision", "thumbnails"] if p.openai else []}


def json_pretty(o) -> str:
    return json.dumps(o, ensure_ascii=False, indent=1)
