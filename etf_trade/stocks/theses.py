"""Stock holdings and the written thesis behind each one.

Holdings live under `stocks:` in config/portfolio.yaml (weights of the whole
account). Theses live in journal/stock_theses.yaml, one entry per held stock:

    MSFT:
      thesis: "Why you own it, in two or three sentences."
      sell_if: ["Concrete condition that would make the thesis wrong", ...]
      entry_date: 2027-02-20
      entry_price: 410.5
      review_by: 2028-02-20
"""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from typing import Any

import yaml


def load_stock_holdings(path: str | Path) -> dict[str, float]:
    p = Path(path)
    if not p.exists():
        return {}
    data = yaml.safe_load(p.read_text()) or {}
    stocks = data.get("stocks") or {}
    return {str(t).upper(): float(w) for t, w in stocks.items() if float(w) != 0}


def load_theses(path: str | Path) -> dict[str, dict[str, Any]]:
    p = Path(path)
    if not p.exists():
        return {}
    data = yaml.safe_load(p.read_text()) or {}
    return {str(t).upper(): dict(v or {}) for t, v in data.items()}


def save_theses(path: str | Path, theses: dict[str, dict[str, Any]]) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    header = ("# Thesis and sell conditions for each stock you hold. Written by\n"
              "# `python -m etf_trade.stocks adopt`; edit by hand if you disagree.\n")
    p.write_text(header + yaml.safe_dump(dict(sorted(theses.items())), sort_keys=False,
                                         allow_unicode=True, width=100))


def adopt(proposed: dict[str, dict[str, Any]], holdings: dict[str, float],
          theses: dict[str, dict[str, Any]], prices: dict[str, float],
          today: date) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """Copy proposed theses for stocks you now hold; drop theses for stocks you sold.

    Entry date and price are kept from an existing thesis (an add or a rewrite
    does not reset them) and otherwise set to today and the run's price.
    """
    out = {t: v for t, v in theses.items() if t in holdings}
    notes = [f"removed {t} (no longer held)" for t in theses if t not in holdings]
    for t, p in proposed.items():
        if t not in holdings:
            continue
        old = out.get(t, {})
        months = int(p.get("review_in_months") or 12)
        out[t] = {
            "thesis": p["thesis"],
            "sell_if": list(p.get("sell_if") or []),
            "entry_date": old.get("entry_date", today.isoformat()),
            "entry_price": old.get("entry_price", round(prices[t], 2) if t in prices else None),
            "written": today.isoformat(),
            "review_by": (today + timedelta(days=round(months * 30.4))).isoformat(),
        }
        notes.append(f"{'updated' if old else 'added'} {t}")
    missing = [t for t in holdings if t not in out]
    if missing:
        notes.append(f"still without a thesis: {', '.join(missing)}")
    return out, notes
