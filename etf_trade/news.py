"""Optional recent headlines per ticker from yfinance (best effort)."""
from __future__ import annotations


def fetch_headlines(tickers: list[str], per_ticker: int = 3) -> dict[str, list[str]]:
    import yfinance as yf

    out: dict[str, list[str]] = {}
    for t in tickers:
        try:
            items = yf.Ticker(t).news or []
        except Exception as e:  # news is optional; never fail the run over it
            print(f"warning: news for {t} unavailable ({e})")
            continue
        titles = []
        for item in items:
            # yfinance has used both a flat and a nested ("content") layout.
            title = item.get("title") or (item.get("content") or {}).get("title")
            if title:
                titles.append(str(title))
            if len(titles) >= per_ticker:
                break
        if titles:
            out[t] = titles
    return out
