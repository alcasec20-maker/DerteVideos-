"""Anthropic Managed Agents (beta) REST client — the official endpoints the SDK wraps
(client.beta.agents / environments / sessions / sessions.events), header managed-agents-2026-04-01.
Verified against the live API: environment + session creation with per-session tool overrides,
custom tool round-trip (agent.custom_tool_use → user.custom_tool_result), usage.list_cost (US cents)."""
from __future__ import annotations

import requests

BASE = "https://api.anthropic.com/v1"
BETA = "managed-agents-2026-04-01"


class AgentAPIError(RuntimeError):
    def __init__(self, status: int, message: str):
        super().__init__(f"Anthropic Agents API {status}: {message}")
        self.status = status


class ManagedAgents:
    def __init__(self, api_key: str, session: requests.Session | None = None, timeout: float = 45):
        self.s = session or requests.Session()
        self.h = {"x-api-key": api_key, "anthropic-version": "2023-06-01", "anthropic-beta": BETA, "content-type": "application/json"}
        self.timeout = timeout

    def _req(self, method: str, path: str, **kw):
        r = self.s.request(method, BASE + path, headers=self.h, timeout=self.timeout, **kw)
        if r.status_code >= 400:
            try:
                msg = r.json().get("error", {}).get("message", r.text)
            except ValueError:
                msg = r.text
            raise AgentAPIError(r.status_code, str(msg)[:400])
        return r.json() if r.content else {}

    # agents / environments
    def get_agent(self, agent_id: str) -> dict:
        return self._req("GET", f"/agents/{agent_id}")

    def list_environments(self) -> list[dict]:
        return self._req("GET", "/environments", params={"limit": 100}).get("data", [])

    def create_environment(self, name: str, description: str = "") -> dict:
        return self._req("POST", "/environments", json={"name": name, "description": description,
                                                        "config": {"type": "cloud", "networking": {"type": "unrestricted"}}})

    def get_environment(self, env_id: str) -> dict:
        return self._req("GET", f"/environments/{env_id}")

    # sessions
    def create_session(self, *, agent_id: str, environment_id: str, extra_tools: list[dict], budget_cents: int,
                       title: str, metadata: dict) -> dict:
        agent = self.get_agent(agent_id)
        tools = [t for t in agent.get("tools", []) if not (t.get("type") == "custom" and t.get("name", "").startswith("dv_"))]
        return self._req("POST", "/sessions", json={
            "agent": {"type": "agent_with_overrides", "id": agent_id, "tools": tools + extra_tools},   # agent resource untouched
            "environment_id": environment_id, "title": title[:200], "metadata": metadata,
            "budget": {"type": "limit", "max_list_cost": {"amount": str(max(1, int(budget_cents))), "currency": "USD"}}})

    def get_session(self, sid: str) -> dict:
        return self._req("GET", f"/sessions/{sid}")

    def update_budget(self, sid: str, cents: int) -> dict:
        return self._req("POST", f"/sessions/{sid}", json={"budget": {"type": "limit", "max_list_cost": {"amount": str(int(cents)), "currency": "USD"}}})

    def archive_session(self, sid: str) -> dict:
        return self._req("POST", f"/sessions/{sid}/archive")

    # events
    def send(self, sid: str, events: list[dict]) -> dict:
        return self._req("POST", f"/sessions/{sid}/events", json={"events": events})

    def message(self, sid: str, text: str) -> dict:
        return self.send(sid, [{"type": "user.message", "content": [{"type": "text", "text": text}]}])

    def tool_result(self, sid: str, tool_use_id: str, text: str, is_error: bool = False) -> dict:
        return self.send(sid, [{"type": "user.custom_tool_result", "custom_tool_use_id": tool_use_id,
                                "content": [{"type": "text", "text": text}], "is_error": is_error}])

    def events(self, sid: str) -> list[dict]:
        out, page = [], None
        for _ in range(50):
            d = self._req("GET", f"/sessions/{sid}/events", params={"limit": 100, **({"page": page} if page else {})})
            out += d.get("data", [])
            page = d.get("next_page")
            if not page:
                break
        return out


def list_cost_usd(session_or_usage: dict) -> float:
    u = session_or_usage.get("usage", session_or_usage) or {}
    try:
        return int((u.get("list_cost") or {}).get("amount", "0")) / 100.0
    except (TypeError, ValueError):
        return 0.0


# Tests replace this with an offline double (never used by production code paths).
CLIENT_FACTORY = None


def client(api_key: str) -> ManagedAgents:
    return CLIENT_FACTORY(api_key) if CLIENT_FACTORY else ManagedAgents(api_key)
