"""Sell rules checked in code. A flag never trades by itself: it forces a decision."""
from __future__ import annotations

from datetime import date
from typing import Any

import pandas as pd


def check_sell_rules(
    table: pd.DataFrame,
    holdings: dict[str, float],
    theses: dict[str, dict[str, Any]],
    rules: dict[str, Any],
    today: date,
) -> dict[str, list[str]]:
    """Return {ticker: [reasons]} for every held stock that trips a rule."""
    flags: dict[str, list[str]] = {}
    for t, w in holdings.items():
        why: list[str] = []
        th = theses.get(t)
        if t not in table.index:
            why.append("not in the stock universe or no data; decide whether to keep it")
            flags[t] = why
            continue
        r = table.loc[t]
        if rules.get("fails_screen", True) and not r["passes_screen"]:
            why.append(f"fails the fundamentals screen ({r['fails_screen']})")
        floor = rules.get("bottom_score_fraction")
        if floor is not None and pd.notna(r["percentile"]) and r["percentile"] < float(floor):
            why.append(f"score ranks {int(r['rank'])} of {int(table['score'].notna().sum())}, "
                       f"in the bottom {float(floor):.0%}")
        max_dd = rules.get("max_drawdown_from_entry")
        last = r.get("last_price", float("nan"))
        if max_dd is not None and th and th.get("entry_price") and pd.notna(last):
            dd = last / float(th["entry_price"]) - 1
            if dd <= -float(max_dd):
                why.append(f"down {-dd:.0%} from your entry price {float(th['entry_price']):.2f}")
        trim = rules.get("trim_above_weight")
        if trim is not None and w > float(trim):
            why.append(f"weight {w:.1%} is above {float(trim):.1%}; consider trimming")
        if not th:
            why.append("no written thesis; run `adopt` after a review or write one")
        else:
            max_age = rules.get("thesis_max_age_days")
            written = th.get("written") or th.get("entry_date")
            if written and max_age is not None:
                age = (today - date.fromisoformat(str(written))).days
                if age > int(max_age):
                    why.append(f"thesis is {age} days old; rewrite it")
            if th.get("review_by") and today > date.fromisoformat(str(th["review_by"])):
                why.append(f"thesis review date {th['review_by']} has passed")
        if why:
            flags[t] = why
    return flags
