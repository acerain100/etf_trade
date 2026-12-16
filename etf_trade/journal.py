"""Trades you actually placed, used to count the weekly trade budget.

This is the seed of the phase 1 trade journal: add one row to journal/trades.csv
for each order you place (date as YYYY-MM-DD, side buy or sell).
"""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import pandas as pd


def trades_in_last_days(path: str | Path, days: int = 7, today: date | None = None) -> int:
    p = Path(path)
    if not p.exists():
        return 0
    df = pd.read_csv(p)
    if df.empty:
        return 0
    today = today or date.today()
    dates = pd.to_datetime(df["date"], errors="coerce").dt.date
    since = today - timedelta(days=days - 1)
    return int(((dates >= since) & (dates <= today)).sum())
