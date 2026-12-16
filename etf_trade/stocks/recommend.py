"""Claude's part of a review: research recent results, then structured picks.

Two requests:
1. Research (optional): Claude uses web search and fetch to read the latest
   earnings releases, filings and news for the candidates and holdings, and
   writes dated notes with sources.
2. Decision: Claude gets the fundamentals table, the code's sell-rule flags,
   current holdings and theses, the risk limits and the research notes, and
   returns picks in a fixed format (structured output).
"""
from __future__ import annotations

import json
from typing import Any, Literal

import pandas as pd
from pydantic import BaseModel

WEB_TOOLS_VERSION = "20260318"
FALLBACK_BETA = "server-side-fallback-2026-07-01"


class StockPick(BaseModel):
    ticker: str
    action: Literal["buy", "add", "hold", "trim", "sell"]
    target_weight: float          # fraction of the whole account after the trade
    confidence: Literal["low", "medium", "high"]
    reason: str                   # why this action now, citing numbers
    thesis: str                   # why own it for years; empty for a full sell
    sell_if: list[str]            # concrete, checkable conditions that would break the thesis
    review_in_months: int         # when to re-read the thesis at the latest


class StockReview(BaseModel):
    summary: str                  # 3-5 sentences on the sleeve and what changed
    picks: list[StockPick]
    watchlist: list[str]          # tickers worth buying later, with a word on what to wait for
    risks: list[str]


RESEARCH_SYSTEM = """You are an equity research assistant for one long-term individual \
investor. You read primary sources first: the company's latest quarterly earnings release, \
its most recent 10-K or 10-Q (risk factors, segment results, guidance), and the earnings \
call summary; then reputable financial news from the last 90 days. Write short, dated \
notes per company: what the latest results showed (revenue, margins, cash flow, guidance), \
anything that changes the long-term picture (competition, regulation, litigation, \
management, capital allocation), and the main risk. Give the source and date for every \
fact. Say plainly when you could not find something. No price targets, no trading advice."""

DECISION_SYSTEM = """You manage the individual-stock sleeve of one investor's account. The \
core of the account is broad ETFs, handled separately; this sleeve holds a small number of \
high-quality companies for years. You run once a quarter. The investor places every trade \
by hand.

How to decide:
- Start from fundamentals: profitability (roe, operating and free cash flow margins), \
balance sheet (net debt to EBITDA, debt to equity), growth (revenue and earnings growth, \
latest year over year) and valuation (earnings yield = 1/PE, free cash flow yield). The \
score and rank combine these; use them as a starting point, not a rule.
- Use the research notes for what the numbers miss: guidance, competitive position, one-off \
items, risks. Do not rely on facts that are not in the table or the notes.
- Price momentum is context only. Never buy or sell because of short-term price moves.
- Patience: holding is the default. Sell when a thesis is broken, not when a stock is merely \
cheaper or dearer than last quarter. Prefer a few well-understood names to many small ones.
- Every stock flagged by the sell rules must get an explicit decision (hold, trim or sell) \
with a reason that addresses the flag.

Rules you must follow:
- Only tickers from the table. Long only. target_weight is a fraction of the whole account.
- Respect the limits given: per-stock, per-sector and whole-sleeve caps, the number of new \
names, and only buy or add stocks that pass the screen.
- Include every current holding in picks.
- For buy, add and hold: write a thesis of two or three sentences and two to four sell_if \
conditions that are concrete and checkable (for example "operating margin below 25% for \
two quarters" or "loses the X contract"), not "if the stock falls".
- For a full sell, thesis may be empty and sell_if an empty list."""


def _fmt(x: Any, pct: bool = True) -> Any:
    if x is None or (isinstance(x, float) and pd.isna(x)):
        return None
    return round(float(x), 4) if pct else round(float(x), 2)


def candidates(table: pd.DataFrame, holdings: dict[str, float], top_n: int) -> list[str]:
    passing = [t for t in table.index if table.at[t, "passes_screen"]][:top_n]
    return list(dict.fromkeys(list(holdings) + passing))


def build_research_prompt(table: pd.DataFrame, tickers: list[str], as_of: str) -> str:
    lines = [f"Today is {as_of}. Research these companies for a quarterly long-term review:"]
    for t in tickers:
        name = table.at[t, "name"] if t in table.index else ""
        lines.append(f"- {t} ({name})")
    lines.append("For each, keep the notes under about 150 words. End with one line per "
                 "company: 'Thesis risk: low/medium/high' and why.")
    return "\n".join(lines)


def build_decision_prompt(
    table: pd.DataFrame,
    holdings: dict[str, float],
    etf_weight: float,
    theses: dict[str, dict[str, Any]],
    flags: dict[str, list[str]],
    risk: dict[str, Any],
    as_of: str,
    research_notes: str | None,
) -> str:
    cols = ["name", "sector", "rank", "score", "passes_screen", "fails_screen",
            "f_quality", "f_value", "f_growth", "f_safety",
            "roe", "operating_margin", "fcf_margin", "net_debt_to_ebitda", "debt_to_equity",
            "revenue_growth", "earnings_growth", "earnings_yield", "fcf_yield",
            "market_cap", "last_price", "ret_12m", "off_high"]
    cols = [c for c in cols if c in table.columns]
    t = table[cols].copy()
    for c in t.columns:
        if c not in ("name", "sector", "rank", "passes_screen", "fails_screen", "market_cap"):
            t[c] = pd.to_numeric(t[c], errors="coerce").round(4)
    if "market_cap" in t:
        t["market_cap"] = (pd.to_numeric(t["market_cap"], errors="coerce") / 1e9).round(1)
        t = t.rename(columns={"market_cap": "market_cap_bn"})

    sleeve = sum(holdings.values())
    sector_now: dict[str, float] = {}
    for tk, w in holdings.items():
        sec = table.at[tk, "sector"] if tk in table.index else "unknown"
        sector_now[sec] = sector_now.get(sec, 0.0) + w
    limits = {
        "max_sleeve_weight": risk["max_sleeve_weight"],
        "max_position_weight": risk["max_position_weight"],
        "max_sector_weight": risk["max_sector_weight"],
        "max_new_positions_this_review": risk["max_new_positions_per_review"],
        "room_left_for_stocks": round(max(0.0, min(
            float(risk["max_sleeve_weight"]),
            1 - float(risk.get("min_cash_weight", 0.0)) - etf_weight)), 4),
    }
    parts = [
        f"Quarterly review as of {as_of}. Fundamentals are the latest reported; decimals "
        "(0.25 = 25%); market_cap_bn in billions of USD; ratios as multiples.",
        t.to_csv(),
        f"Current stock holdings (share of the whole account; sleeve total {sleeve:.1%}; "
        f"ETFs take {etf_weight:.1%} of the account):",
        json.dumps(holdings, indent=2) if holdings else "None yet; the sleeve is empty.",
        "Sector weights of current stock holdings:",
        json.dumps({k: round(v, 4) for k, v in sector_now.items()}, indent=2) if sector_now else "None.",
        "Current theses:",
        json.dumps(theses, indent=2, default=str) if theses else "None.",
        "Sell-rule flags raised by code (each needs an explicit decision):",
        json.dumps(flags, indent=2) if flags else "None.",
        "Limits:",
        json.dumps(limits, indent=2),
    ]
    if research_notes:
        parts += ["Research notes (from the web, dated, with sources):", research_notes]
    else:
        parts += ["No research notes this time; rely on the table and say so where it matters."]
    parts.append("Give your review.")
    return "\n\n".join(parts)


def _base_kwargs(cfg: dict[str, Any]) -> dict[str, Any]:
    kw: dict[str, Any] = dict(
        model=cfg.get("model", "claude-opus-5-5"),
        max_tokens=int(cfg.get("max_tokens", 16000)),
        thinking={"type": "adaptive"},
        output_config={"effort": cfg.get("effort", "high")},
    )
    if cfg.get("server_side_fallback", True):
        kw["betas"] = [FALLBACK_BETA]
        kw["fallbacks"] = "default"
    return kw


def _meta(r) -> dict[str, Any]:
    return {"id": r.id, "model": r.model, "stop_reason": r.stop_reason,
            "usage": r.usage.model_dump() if r.usage else None}


def _check_stop(r, what: str) -> None:
    if r.stop_reason == "refusal":
        raise RuntimeError(f"Claude declined the {what}: {getattr(r, 'stop_details', None)}")
    if r.stop_reason == "max_tokens":
        raise RuntimeError(f"Claude's {what} was cut off; raise claude.max_tokens in config/stocks.yaml")


def run_research(prompt: str, cfg: dict[str, Any], client, max_continuations: int = 4):
    """Return (notes text, list of response metadata)."""
    research = cfg.get("research") or {}
    kw = _base_kwargs(cfg)
    kw["system"] = RESEARCH_SYSTEM
    kw["tools"] = [
        {"type": f"web_search_{WEB_TOOLS_VERSION}", "name": "web_search",
         "max_uses": int(research.get("max_searches", 20))},
        {"type": f"web_fetch_{WEB_TOOLS_VERSION}", "name": "web_fetch",
         "max_uses": int(research.get("max_searches", 20))},
    ]
    messages: list[dict[str, Any]] = [{"role": "user", "content": prompt}]
    metas = []
    texts: list[str] = []
    for _ in range(max_continuations + 1):
        r = client.beta.messages.create(messages=messages, **kw)
        metas.append(_meta(r))
        _check_stop(r, "research")
        texts += [b.text for b in r.content if getattr(b, "type", "") == "text"]
        if r.stop_reason != "pause_turn":
            break
        # The server-side tool loop paused; send the response back unchanged to resume.
        messages.append({"role": "assistant", "content": r.content})
    return "\n".join(t for t in texts if t.strip()).strip(), metas


def get_review(prompt: str, cfg: dict[str, Any], client):
    kw = _base_kwargs(cfg)
    r = client.beta.messages.parse(system=DECISION_SYSTEM,
                                   messages=[{"role": "user", "content": prompt}],
                                   output_format=StockReview, **kw)
    _check_stop(r, "review")
    if r.parsed_output is None:
        raise RuntimeError("Claude's review did not match the expected format")
    return r.parsed_output, _meta(r)
