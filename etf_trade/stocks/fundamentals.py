"""Company fundamentals: download with yfinance, or read a saved CSV.

Every metric is a plain fraction (0.25 = 25%) or a ratio, one row per ticker.
Missing values are NaN; the scoring and screen handle them.
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pandas as pd

COLUMNS = [
    "name", "sector", "market_cap", "price",
    "roe", "operating_margin", "gross_margin", "fcf_margin",
    "debt_to_equity", "net_debt_to_ebitda",
    "revenue_growth", "earnings_growth",
    "earnings_yield", "fcf_yield", "free_cashflow",
]


def _num(x: Any) -> float:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return math.nan
    return v if math.isfinite(v) else math.nan


def _div(a: float, b: float) -> float:
    return a / b if (math.isfinite(a) and math.isfinite(b) and b != 0) else math.nan


def metrics_from_info(info: dict[str, Any]) -> dict[str, float]:
    """Turn a yfinance `Ticker.info` dict into our metrics."""
    mcap = _num(info.get("marketCap"))
    revenue = _num(info.get("totalRevenue"))
    fcf = _num(info.get("freeCashflow"))
    ebitda = _num(info.get("ebitda"))
    debt = _num(info.get("totalDebt"))
    cash = _num(info.get("totalCash"))
    pe = _num(info.get("forwardPE"))
    if not (pe > 0):
        pe = _num(info.get("trailingPE"))
    net_debt = (debt if math.isfinite(debt) else 0.0) - (cash if math.isfinite(cash) else 0.0)
    return {
        "market_cap": mcap,
        "price": _num(info.get("currentPrice") or info.get("regularMarketPrice")),
        "roe": _num(info.get("returnOnEquity")),
        "operating_margin": _num(info.get("operatingMargins")),
        "gross_margin": _num(info.get("grossMargins")),
        "fcf_margin": _div(fcf, revenue),
        # yfinance reports debt/equity in percent (150 means 1.5x).
        "debt_to_equity": _div(_num(info.get("debtToEquity")), 100.0),
        "net_debt_to_ebitda": (_div(net_debt, ebitda) if math.isfinite(debt) and ebitda > 0
                               else math.nan),
        "revenue_growth": _num(info.get("revenueGrowth")),
        "earnings_growth": _num(info.get("earningsGrowth")),
        "earnings_yield": _div(1.0, pe) if pe > 0 else math.nan,
        "fcf_yield": _div(fcf, mcap),
        "free_cashflow": fcf,
    }


def fetch_fundamentals(universe: dict[str, dict[str, str]]) -> pd.DataFrame:
    import yfinance as yf

    rows = []
    for ticker, meta in universe.items():
        try:
            info = yf.Ticker(ticker).info or {}
        except Exception as e:  # one bad ticker should not stop the review
            print(f"warning: fundamentals for {ticker} unavailable ({e})")
            info = {}
        row = {"ticker": ticker, "name": meta.get("name", ""), "sector": meta.get("sector", "")}
        row.update(metrics_from_info(info))
        rows.append(row)
    df = pd.DataFrame(rows).set_index("ticker")
    empty = df["market_cap"].isna() & df["roe"].isna()
    if empty.all():
        raise RuntimeError("yfinance returned no fundamentals; check the network")
    if empty.any():
        print(f"warning: no fundamentals for {', '.join(df.index[empty])}")
    return df[COLUMNS]


def load_fundamentals_csv(path: str | Path, universe: dict[str, dict[str, str]]) -> pd.DataFrame:
    """Read a CSV with a `ticker` column and any of COLUMNS; fill name/sector from config."""
    df = pd.read_csv(path).set_index("ticker")
    for col in COLUMNS:
        if col not in df.columns:
            df[col] = math.nan if col not in ("name", "sector") else ""
    for t in df.index:
        meta = universe.get(t, {})
        if not isinstance(df.at[t, "name"], str) or not df.at[t, "name"]:
            df.at[t, "name"] = meta.get("name", "")
        if not isinstance(df.at[t, "sector"], str) or not df.at[t, "sector"]:
            df.at[t, "sector"] = meta.get("sector", "")
    return df[COLUMNS]
