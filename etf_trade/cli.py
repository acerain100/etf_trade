"""Command line entry point: python -m etf_trade [options]."""
from __future__ import annotations

import argparse
import sys

from .config import load_portfolio, load_settings
from .data import fetch_prices, load_prices_csv
from .journal import trades_in_last_days
from .report import render_report, save_run
from .signals import compute_signals


def main(argv: list[str] | None = None, client=None) -> int:
    ap = argparse.ArgumentParser(prog="etf_trade",
                                 description="Rank ETFs and get trade recommendations from Claude.")
    ap.add_argument("--config", default="config/settings.yaml")
    ap.add_argument("--portfolio", help="holdings YAML (default: portfolio_file in settings)")
    ap.add_argument("--journal", default="journal/trades.csv",
                    help="CSV of trades you placed, used for the weekly trade limit")
    ap.add_argument("--prices-csv", help="use saved prices instead of downloading")
    ap.add_argument("--no-claude", action="store_true",
                    help="only compute and print the signal ranking")
    ap.add_argument("--no-save", action="store_true", help="do not write a run folder")
    args = ap.parse_args(argv)

    settings = load_settings(args.config)
    universe = settings["universe"]
    tickers = list(universe)
    risk = settings["risk"]
    holdings = load_portfolio(args.portfolio or settings.get("portfolio_file", "config/portfolio.yaml"))

    prices = (load_prices_csv(args.prices_csv) if args.prices_csv
              else fetch_prices(tickers, settings["signals"].get("history_period", "2y")))
    prices = prices[[t for t in tickers if t in prices.columns]]
    signals = compute_signals(prices, settings["signals"])

    trades_left = max(0, int(risk["max_trades_per_week"]) - trades_in_last_days(args.journal))

    rec = checked = meta = None
    inputs = {"settings": settings, "holdings": holdings, "trades_left": trades_left}
    if not args.no_claude:
        from .recommend import build_user_prompt, get_recommendation
        from .risk import check_recommendation

        headlines = None
        news_cfg = settings.get("news") or {}
        if news_cfg.get("enabled"):
            from .news import fetch_headlines
            top = list(signals.index[: int(news_cfg.get("top_n_tickers", 8))])
            headlines = fetch_headlines(top, int(news_cfg.get("headlines_per_ticker", 3)))
        prompt = build_user_prompt(signals, universe, holdings, risk, trades_left, headlines)
        inputs["prompt"] = prompt
        rec, meta = get_recommendation(prompt, settings.get("claude") or {}, client=client)
        checked = check_recommendation(rec, holdings, set(signals.index), risk, trades_left)

    report_md = render_report(signals, universe, holdings, trades_left, rec, checked)
    print(report_md)
    if not args.no_save:
        run_dir = save_run(settings.get("runs_dir", "runs"), report_md, signals, inputs,
                           rec, checked, meta)
        print(f"Saved this run to {run_dir}/", file=sys.stderr)
    return 0
