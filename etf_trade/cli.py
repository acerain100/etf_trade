"""Command line entry point: python -m etf_trade [options]."""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, time
from zoneinfo import ZoneInfo

from .config import load_portfolio, load_settings
from .data import fetch_prices, load_prices_csv
from .journal import trades_in_last_days
from .report import render_report, save_run
from .signals import compute_signals
from .stocks.theses import load_stock_holdings


def pick_session(now_local: datetime, midday_after: str = "10:00") -> str:
    h, m = (int(x) for x in midday_after.split(":"))
    return "pre_open" if now_local.time() < time(h, m) else "midday"


def main(argv: list[str] | None = None, client=None, now: datetime | None = None) -> int:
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
    ap.add_argument("--session", choices=["auto", "pre_open", "midday"], default="auto",
                    help="which daily run this is (auto: pick from the Central time)")
    ap.add_argument("--force", action="store_true",
                    help="run even on a weekend or market holiday")
    args = ap.parse_args(argv)

    settings = load_settings(args.config)
    cadence = settings.get("cadence") or {}
    tz = ZoneInfo(cadence.get("timezone", "America/Chicago"))
    now_local = now or datetime.now(tz)
    session = (args.session if args.session != "auto"
               else pick_session(now_local, cadence.get("midday_after", "10:00")))
    if now_local.weekday() >= 5 and not args.force:
        print(f"{now_local:%A}: market closed, skipping (use --force to run anyway)")
        return 0
    universe = settings["universe"]
    tickers = list(universe)
    risk = settings["risk"]
    portfolio_path = args.portfolio or settings.get("portfolio_file", "config/portfolio.yaml")
    holdings = load_portfolio(portfolio_path)
    stock_weight = sum(load_stock_holdings(portfolio_path).values())

    prices = (load_prices_csv(args.prices_csv) if args.prices_csv
              else fetch_prices(tickers, settings["signals"].get("history_period", "2y")))
    prices = prices[[t for t in tickers if t in prices.columns]]
    signals = compute_signals(prices, settings["signals"])
    if (session == "midday" and not args.force and not args.prices_csv
            and signals["as_of"].max() != now_local.date().isoformat()):
        print(f"No prices for today ({now_local:%Y-%m-%d}); market holiday? Skipping midday run.")
        return 0

    trades_left = max(0, int(risk["max_trades_per_week"]) - trades_in_last_days(args.journal))

    rec = checked = meta = None
    inputs = {"settings": settings, "holdings": holdings, "stock_weight": stock_weight,
              "trades_left": trades_left,
              "session": session, "run_time": now_local.isoformat()}
    if not args.no_claude:
        from .recommend import build_user_prompt, get_recommendation
        from .risk import check_recommendation

        headlines = None
        news_cfg = settings.get("news") or {}
        if news_cfg.get("enabled"):
            from .news import fetch_headlines
            top = list(signals.index[: int(news_cfg.get("top_n_tickers", 8))])
            headlines = fetch_headlines(top, int(news_cfg.get("headlines_per_ticker", 3)))
        prompt = build_user_prompt(signals, universe, holdings, risk, trades_left, headlines,
                                   session=session, stock_weight=stock_weight)
        inputs["prompt"] = prompt
        rec, meta = get_recommendation(prompt, settings.get("claude") or {}, client=client)
        checked = check_recommendation(rec, holdings, set(signals.index), risk, trades_left,
                                       reserved_weight=stock_weight)

    report_md = render_report(signals, universe, holdings, trades_left, rec, checked,
                              session=session, stock_weight=stock_weight)
    print(report_md)
    if not args.no_save:
        run_dir = save_run(settings.get("runs_dir", "runs"), report_md, signals, inputs,
                           rec, checked, meta, now=now_local, session=session)
        print(f"Saved this run to {run_dir}/", file=sys.stderr)
    return 0
