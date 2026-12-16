"""Hard risk checks applied to Claude's picks before anything is shown as a trade.

Claude is told the rules, but the rules are enforced here so a bad answer can
never reach the report as an actionable trade.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .recommend import Recommendation


@dataclass
class Trade:
    ticker: str
    action: str             # buy or sell
    current_weight: float
    target_weight: float
    confidence: str
    reason: str

    @property
    def change(self) -> float:
        return self.target_weight - self.current_weight


@dataclass
class CheckedRecommendation:
    trades: list[Trade] = field(default_factory=list)
    holds: list[dict[str, Any]] = field(default_factory=list)
    rejected: list[dict[str, Any]] = field(default_factory=list)
    target_weights: dict[str, float] = field(default_factory=dict)
    cash_weight: float = 1.0


def check_recommendation(
    rec: Recommendation,
    holdings: dict[str, float],
    allowed: set[str],
    risk: dict[str, Any],
    trades_left: int,
    reserved_weight: float = 0.0,
) -> CheckedRecommendation:
    """reserved_weight: share of the account held outside the ETF list (the
    long-term stock sleeve). It counts toward the 100% total but is not traded here."""
    max_w = float(risk["max_position_weight"])
    min_cash = float(risk.get("min_cash_weight", 0.0))
    min_change = float(risk.get("min_weight_change", 0.0))
    out = CheckedRecommendation()
    targets = dict(holdings)  # start from current; only approved changes move it
    seen: set[str] = set()

    candidates: list[Trade] = []
    for p in rec.picks:
        t = p.ticker.upper().strip()
        cur = float(holdings.get(t, 0.0))
        def reject(why: str) -> None:
            out.rejected.append({"ticker": t, "action": p.action,
                                 "target_weight": p.target_weight, "why": why})
        if t in seen:
            reject("duplicate pick for this ticker")
            continue
        seen.add(t)
        if t not in allowed:
            reject("not in the configured universe")
            continue
        if p.target_weight < 0:
            reject("negative weight (shorting is not allowed)")
            continue
        if p.target_weight > max_w + 1e-9:
            reject(f"target {p.target_weight:.1%} is above the {max_w:.0%} position limit")
            continue
        diff = p.target_weight - cur
        if p.action == "hold" or abs(diff) < min_change:
            out.holds.append({"ticker": t, "weight": cur, "reason": p.reason})
            continue
        if (p.action == "buy" and diff < 0) or (p.action == "sell" and diff > 0):
            reject(f"action '{p.action}' contradicts the target "
                   f"({cur:.1%} -> {p.target_weight:.1%})")
            continue
        candidates.append(Trade(t, p.action, cur, p.target_weight, p.confidence, p.reason))

    # Sells first: they free cash and reduce risk. Then buys by confidence.
    order = {"high": 0, "medium": 1, "low": 2}
    candidates.sort(key=lambda tr: (tr.action != "sell", order.get(tr.confidence, 3)))
    for tr in candidates:
        if len(out.trades) >= trades_left:
            out.rejected.append({"ticker": tr.ticker, "action": tr.action,
                                 "target_weight": tr.target_weight,
                                 "why": "weekly trade limit reached"})
            continue
        trial = dict(targets)
        trial[tr.ticker] = tr.target_weight
        invested = sum(trial.values()) + reserved_weight
        # Sells always pass this check: they only lower the amount invested.
        if tr.action == "buy" and invested > 1 - min_cash + 1e-9:
            out.rejected.append({
                "ticker": tr.ticker, "action": tr.action,
                "target_weight": tr.target_weight,
                "why": (f"would invest {invested:.1%}; leverage is not allowed"
                        f"{f' and {min_cash:.0%} must stay in cash' if min_cash else ''}"),
            })
            continue
        targets = trial
        out.trades.append(tr)

    out.target_weights = {t: w for t, w in sorted(targets.items()) if w > 1e-9}
    out.cash_weight = max(0.0, 1.0 - sum(out.target_weights.values()) - reserved_weight)
    return out
