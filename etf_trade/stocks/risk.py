"""Hard limits on Claude's stock picks. A pick that breaks a rule is listed as
rejected and never reaches the report as a trade."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pandas as pd

from .recommend import StockReview

BUYS = {"buy", "add"}
SELLS = {"trim", "sell"}


@dataclass
class StockTrade:
    ticker: str
    action: str
    current_weight: float
    target_weight: float
    confidence: str
    reason: str
    thesis: str
    sell_if: list[str]
    review_in_months: int

    @property
    def change(self) -> float:
        return self.target_weight - self.current_weight


@dataclass
class CheckedReview:
    trades: list[StockTrade] = field(default_factory=list)
    holds: list[dict[str, Any]] = field(default_factory=list)
    rejected: list[dict[str, Any]] = field(default_factory=list)
    unaddressed_flags: list[str] = field(default_factory=list)
    target_weights: dict[str, float] = field(default_factory=dict)
    sleeve_weight: float = 0.0
    theses: dict[str, dict[str, Any]] = field(default_factory=dict)


def check_review(
    review: StockReview,
    holdings: dict[str, float],
    table: pd.DataFrame,
    risk: dict[str, Any],
    etf_weight: float = 0.0,
    flags: dict[str, list[str]] | None = None,
) -> CheckedReview:
    max_pos = float(risk["max_position_weight"])
    max_sleeve = float(risk["max_sleeve_weight"])
    max_sector = float(risk["max_sector_weight"])
    max_new = int(risk["max_new_positions_per_review"])
    min_change = float(risk.get("min_weight_change", 0.0))
    min_cash = float(risk.get("min_cash_weight", 0.0))
    out = CheckedReview()
    targets = dict(holdings)
    seen: set[str] = set()

    def sector(t: str) -> str:
        return str(table.at[t, "sector"]) if t in table.index else "unknown"

    candidates: list[StockTrade] = []
    for p in review.picks:
        t = p.ticker.upper().strip()
        cur = float(holdings.get(t, 0.0))

        def reject(why: str) -> None:
            out.rejected.append({"ticker": t, "action": p.action,
                                 "target_weight": p.target_weight, "why": why})
        if t in seen:
            reject("duplicate pick for this ticker")
            continue
        seen.add(t)
        if t not in table.index:
            reject("not in the stock universe")
            continue
        if p.target_weight < 0:
            reject("negative weight (shorting is not allowed)")
            continue
        if p.target_weight > max_pos + 1e-9:
            reject(f"target {p.target_weight:.1%} is above the {max_pos:.0%} per-stock limit")
            continue
        if p.target_weight > 0 and (not p.thesis.strip() or not p.sell_if):
            reject("a stock to own needs a written thesis and at least one sell condition")
            continue
        if p.action == "sell" and p.target_weight > 1e-9:
            p = p.model_copy(update={"action": "trim"})  # a partial sell is a trim
        diff = p.target_weight - cur
        if p.action == "hold" or abs(diff) < min_change:
            out.holds.append({"ticker": t, "weight": cur, "reason": p.reason})
            if cur > 0:
                out.theses[t] = _thesis(p)
            continue
        if (p.action in BUYS and diff < 0) or (p.action in SELLS and diff > 0):
            reject(f"action '{p.action}' contradicts the target ({cur:.1%} -> {p.target_weight:.1%})")
            continue
        if p.action in BUYS and not bool(table.at[t, "passes_screen"]):
            reject(f"fails the fundamentals screen ({table.at[t, 'fails_screen']})")
            continue
        if p.action == "buy" and cur > 0:
            p = p.model_copy(update={"action": "add"})
        if p.action == "add" and cur == 0:
            p = p.model_copy(update={"action": "buy"})
        candidates.append(StockTrade(t, p.action, cur, p.target_weight, p.confidence, p.reason,
                                     p.thesis, list(p.sell_if), p.review_in_months))

    # Sells first (they free room), then buys by confidence.
    order = {"high": 0, "medium": 1, "low": 2}
    candidates.sort(key=lambda tr: (tr.action not in SELLS, order.get(tr.confidence, 3)))
    new_names = 0
    for tr in candidates:
        def reject_tr(why: str) -> None:
            out.rejected.append({"ticker": tr.ticker, "action": tr.action,
                                 "target_weight": tr.target_weight, "why": why})
        trial = dict(targets)
        trial[tr.ticker] = tr.target_weight
        if tr.action in BUYS:
            if tr.action == "buy" and new_names >= max_new:
                reject_tr(f"only {max_new} new stocks per review")
                continue
            sleeve = sum(trial.values())
            if sleeve > max_sleeve + 1e-9:
                reject_tr(f"stocks would be {sleeve:.1%} of the account, above the {max_sleeve:.0%} cap")
                continue
            sec = sector(tr.ticker)
            sec_w = sum(w for k, w in trial.items() if sector(k) == sec)
            if sec_w > max_sector + 1e-9:
                reject_tr(f"{sec} would be {sec_w:.1%} of the account, above the {max_sector:.0%} cap")
                continue
            if sleeve + etf_weight > 1 - min_cash + 1e-9:
                reject_tr(f"not enough cash: ETFs {etf_weight:.1%} + stocks {sleeve:.1%} exceed "
                          f"{1 - min_cash:.0%}; sell some ETFs first")
                continue
            if tr.action == "buy":
                new_names += 1
        targets = trial
        out.trades.append(tr)
        if tr.target_weight > 0:
            out.theses[tr.ticker] = _thesis(tr)

    out.target_weights = {t: w for t, w in sorted(targets.items()) if w > 1e-9}
    out.sleeve_weight = sum(out.target_weights.values())
    picked = {p.ticker.upper().strip() for p in review.picks}
    out.unaddressed_flags = [t for t in (flags or {}) if t not in picked]
    return out


def _thesis(p) -> dict[str, Any]:
    return {"thesis": p.thesis, "sell_if": list(p.sell_if),
            "review_in_months": int(p.review_in_months)}
