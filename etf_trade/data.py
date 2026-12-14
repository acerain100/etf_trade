"""Price data: download with yfinance, or read a saved CSV for offline runs."""
from __future__ import annotations

from pathlib import Path

import pandas as pd


def fetch_prices(tickers: list[str], period: str = "2y") -> pd.DataFrame:
    """Daily adjusted closes, one column per ticker, oldest row first."""
    import yfinance as yf

    raw = yf.download(
        tickers, period=period, interval="1d", auto_adjust=True,
        progress=False, group_by="column", threads=True,
    )
    if raw is None or raw.empty:
        raise RuntimeError("yfinance returned no data; check the network or tickers")
    closes = raw["Close"]
    if isinstance(closes, pd.Series):  # single ticker
        closes = closes.to_frame(name=tickers[0])
    closes = closes.dropna(how="all").sort_index()
    missing = [t for t in tickers if t not in closes.columns or closes[t].dropna().empty]
    if missing:
        print(f"warning: no price data for {', '.join(missing)}; they will be skipped")
        closes = closes.drop(columns=[t for t in missing if t in closes.columns])
    return closes


def load_prices_csv(path: str | Path) -> pd.DataFrame:
    """Read a CSV with a date index and one close-price column per ticker."""
    df = pd.read_csv(path, index_col=0, parse_dates=True)
    return df.sort_index()
