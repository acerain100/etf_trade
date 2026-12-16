"""Fundamentals screen, factor score and price context for each stock."""
from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd

TRADING_DAYS = 252


def screen(f: pd.DataFrame, cfg: dict[str, Any], skip_safety: set[str]) -> pd.Series:
    """Return the reasons a stock fails the screen ('' when it passes)."""
    out = {}
    for t, r in f.iterrows():
        why = []
        mcap = r["market_cap"]
        if not (mcap >= float(cfg.get("min_market_cap_usd", 0))):
            why.append("market cap too small or unknown")
        if cfg.get("require_positive_fcf", True) and not (r["free_cashflow"] > 0):
            why.append("free cash flow not positive" if pd.notna(r["free_cashflow"])
                       else "free cash flow unknown")
        max_lev = cfg.get("max_net_debt_to_ebitda")
        if (max_lev is not None and r["sector"] not in skip_safety
                and pd.notna(r["net_debt_to_ebitda"]) and r["net_debt_to_ebitda"] > float(max_lev)):
            why.append(f"net debt/EBITDA {r['net_debt_to_ebitda']:.1f}x above {float(max_lev):.1f}x")
        min_roe = cfg.get("min_roe")
        if min_roe is not None and not (r["roe"] >= float(min_roe)):
            why.append("return on equity below minimum" if pd.notna(r["roe"])
                       else "return on equity unknown")
        out[t] = "; ".join(why)
    return pd.Series(out, dtype=str)


def _z(s: pd.Series) -> pd.Series:
    s = s.astype(float)
    std = s.std(ddof=0)
    if not np.isfinite(std) or std == 0:
        return pd.Series(0.0, index=s.index).where(s.notna())
    return ((s - s.mean()) / std).clip(-3, 3)


def score(f: pd.DataFrame, factors: dict[str, Any], skip_safety: set[str]) -> pd.DataFrame:
    """Add one column per factor, a composite `score`, `rank` and `percentile` (1 = best)."""
    df = f.copy()
    composite = pd.Series(0.0, index=df.index)
    weight_used = pd.Series(0.0, index=df.index)
    for name, spec in factors.items():
        parts = []
        for metric, sign in (spec.get("metrics") or {}).items():
            col = df[metric].astype(float)
            if name == "safety":
                col = col.where(~df["sector"].isin(skip_safety))
            parts.append(float(sign) * _z(col))
        factor = pd.concat(parts, axis=1).mean(axis=1, skipna=True) if parts else pd.Series(np.nan, index=df.index)
        df[f"f_{name}"] = factor
        w = float(spec.get("weight", 0))
        composite = composite + w * factor.fillna(0.0)
        weight_used = weight_used + w * factor.notna()
    # Re-weight over the factors a stock has data for, so missing data is neutral.
    df["score"] = (composite / weight_used.replace(0, np.nan))
    df = df.sort_values("score", ascending=False, na_position="last")
    df["rank"] = df["score"].rank(ascending=False, method="first").astype("Int64")
    n = int(df["score"].notna().sum())
    df["percentile"] = 1 - (df["rank"].astype(float) - 1) / max(n - 1, 1)
    return df


def price_context(prices: pd.DataFrame) -> pd.DataFrame:
    """12-month return, drawdown from the 1-year high, and price vs 200-day average."""
    rows = {}
    for t in prices.columns:
        s = prices[t].dropna()
        if s.empty:
            continue
        last = float(s.iloc[-1])
        year = s.iloc[-TRADING_DAYS:]
        rows[t] = {
            "last_price": last,
            "price_date": s.index[-1].date().isoformat(),
            "ret_12m": (last / float(s.iloc[-TRADING_DAYS - 1]) - 1) if len(s) > TRADING_DAYS else math.nan,
            "off_high": last / float(year.max()) - 1,
            "vs_200dma": (last / float(s.iloc[-200:].mean()) - 1) if len(s) >= 200 else math.nan,
        }
    return pd.DataFrame.from_dict(rows, orient="index")


def build_table(fund: pd.DataFrame, prices: pd.DataFrame | None, cfg: dict[str, Any]) -> pd.DataFrame:
    skip = set(cfg.get("skip_safety_sectors") or [])
    df = score(fund, cfg["factors"], skip)
    df["fails_screen"] = screen(df, cfg.get("screen") or {}, skip).reindex(df.index).fillna("")
    df["passes_screen"] = df["fails_screen"] == ""
    if prices is not None and not prices.empty:
        df = df.join(price_context(prices), how="left")
    return df
