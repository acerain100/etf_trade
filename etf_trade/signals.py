"""Momentum, trend and volatility signals, combined into one ranking score."""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

TRADING_DAYS = 252


def _period_return(s: pd.Series, window: int, skip: int = 0) -> float:
    s = s.dropna()
    if len(s) < window + skip + 1:
        return np.nan
    end = s.iloc[-1 - skip]
    start = s.iloc[-1 - skip - window]
    return float(end / start - 1)


def compute_signals(prices: pd.DataFrame, cfg: dict[str, Any]) -> pd.DataFrame:
    """One row per ticker with raw signals, z-scores, composite score and rank."""
    windows: dict[str, int] = cfg["momentum_windows"]
    skip = int(cfg.get("skip_recent_days", 0))
    trend_window = int(cfg["trend_window"])
    vol_window = int(cfg["volatility_window"])

    rows = []
    for ticker in prices.columns:
        s = prices[ticker].dropna()
        if s.empty:
            continue
        row: dict[str, Any] = {"ticker": ticker, "price": float(s.iloc[-1]),
                               "as_of": s.index[-1].date().isoformat()}
        for name, w in windows.items():
            # Only the longest (12-month) window skips the most recent month.
            row[name] = _period_return(s, w - skip if name == "mom_12m" else w,
                                       skip if name == "mom_12m" else 0)
        if len(s) >= trend_window:
            sma = float(s.iloc[-trend_window:].mean())
            row["sma_200"] = sma
            row["trend"] = float(s.iloc[-1] / sma - 1)
        else:
            row["sma_200"] = np.nan
            row["trend"] = np.nan
        row["above_200dma"] = bool(row["trend"] > 0) if not np.isnan(row["trend"]) else None
        rets = s.pct_change().dropna().iloc[-vol_window:]
        row["volatility"] = (float(rets.std() * np.sqrt(TRADING_DAYS))
                             if len(rets) >= vol_window // 2 else np.nan)
        rows.append(row)

    df = pd.DataFrame(rows).set_index("ticker")
    weights: dict[str, float] = cfg["weights"]
    score = pd.Series(0.0, index=df.index)
    for col, w in weights.items():
        z = _zscore(df[col])
        df[f"z_{col}"] = z
        score = score + w * z.fillna(0.0)
    # A ticker with no usable signals at all should not rank.
    has_data = df[list(weights)].notna().any(axis=1)
    df["score"] = score.where(has_data)
    df = df.sort_values("score", ascending=False)
    df["rank"] = df["score"].rank(ascending=False, method="first").astype("Int64")
    return df


def _zscore(s: pd.Series) -> pd.Series:
    s = s.astype(float)
    std = s.std(ddof=0)
    if not np.isfinite(std) or std == 0:
        return pd.Series(0.0, index=s.index).where(s.notna())
    return (s - s.mean()) / std
