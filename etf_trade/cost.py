"""Estimate the API cost of a run from the token usage the API reports."""
from __future__ import annotations

from typing import Any

# Claude Opus 5.5 list prices (USD), checked 2026-12. Override in settings.yaml
# under claude.pricing if they change or you switch models.
DEFAULT_PRICING = {
    "input_per_mtok": 4.00,
    "output_per_mtok": 20.00,
    "cache_write_per_mtok": 5.00,
    "cache_read_per_mtok": 0.20,
    "web_search_per_1k": 10.00,
}


def usage_cost(usage: dict[str, Any] | None, pricing: dict[str, float] | None = None) -> float:
    if not usage:
        return 0.0
    p = {**DEFAULT_PRICING, **(pricing or {})}
    searches = ((usage.get("server_tool_use") or {}).get("web_search_requests") or 0)
    return (
        (usage.get("input_tokens") or 0) * p["input_per_mtok"] / 1e6
        + (usage.get("output_tokens") or 0) * p["output_per_mtok"] / 1e6
        + (usage.get("cache_creation_input_tokens") or 0) * p["cache_write_per_mtok"] / 1e6
        + (usage.get("cache_read_input_tokens") or 0) * p["cache_read_per_mtok"] / 1e6
        + searches * p["web_search_per_1k"] / 1000
    )


def run_cost(research_meta: dict[str, Any] | None, rec_meta: dict[str, Any] | None,
             pricing: dict[str, float] | None = None) -> dict[str, float]:
    research = sum(usage_cost(u, pricing) for u in (research_meta or {}).get("usage") or [])
    picks = usage_cost((rec_meta or {}).get("usage"), pricing)
    return {"research_usd": round(research, 4), "picks_usd": round(picks, 4),
            "total_usd": round(research + picks, 4)}
