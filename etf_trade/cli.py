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


SESSIONS = ("pre_open", "midday", "after_close")


def _hhmm(s: str) -> time:
    h, m = (int(x) for x in s.split(":"))
    return time(h, m)


def pick_session(now_local: datetime, market_open: str = "08:30",
                 market_close: str = "15:00") -> str:
    """Which run this is, from the local time: before the open, during, or after."""
    t = now_local.time()
    if t < _hhmm(market_open):
        return "pre_open"
    if t < _hhmm(market_close):
        return "midday"
    return "after_close"


def main(argv: list[str] | None = None, client=None, now: datetime | None = None) -> int:
    try:
        return _main(argv, client, now)
    except Exception as e:
        # Tell the phone / Mac when a scheduled run breaks, then fail as before.
        pre = argparse.ArgumentParser(add_help=False)
        pre.add_argument("--config", default="config/settings.yaml")
        pre.add_argument("--no-notify", action="store_true")
        known, _ = pre.parse_known_args(argv)
        if not known.no_notify:
            from .notify import load_notify_config, notify
            notify("ETF run failed", f"{type(e).__name__}: {e}"[:300],
                   load_notify_config(known.config), tags=["warning"], priority=4)
        raise


def _main(argv: list[str] | None = None, client=None, now: datetime | None = None) -> int:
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
    ap.add_argument("--no-notify", action="store_true",
                    help="do not send phone or Mac notifications for this run")
    ap.add_argument("--no-research", action="store_true",
                    help="skip the web search for news and policy")
    ap.add_argument("--session", choices=["auto", *SESSIONS], default="auto",
                    help="which daily run this is; checked against the clock "
                         "(auto: before the open, during market hours, or after the close)")
    ap.add_argument("--force", action="store_true",
                    help="run even on a weekend or market holiday")
    args = ap.parse_args(argv)

    settings = load_settings(args.config)
    cadence = settings.get("cadence") or {}
    tz = ZoneInfo(cadence.get("timezone", "America/Chicago"))
    now_local = now or datetime.now(tz)
    session = pick_session(now_local, cadence.get("market_open", "08:30"),
                           cadence.get("market_close", "15:00"))
    if args.session not in ("auto", session):
        # e.g. a midday cron job that ran late because the computer was asleep
        print(f"note: asked for a {args.session} run, but it is {now_local:%H:%M} "
              f"{now_local.tzname()}, so this run counts as {session}", file=sys.stderr)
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
    if (session != "pre_open" and not args.force and not args.prices_csv
            and signals["as_of"].max() != now_local.date().isoformat()):
        print(f"No prices for today ({now_local:%Y-%m-%d}); market holiday? "
              f"Skipping this {session} run.")
        return 0

    trades_left = max(0, int(risk["max_trades_per_week"]) - trades_in_last_days(args.journal))

    rec = checked = meta = research = None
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
        research_cfg = settings.get("research") or {}
        if research_cfg.get("enabled", True) and not args.no_research:
            from .research import build_etf_research_prompt, web_research
            question = build_etf_research_prompt(
                signals, universe, holdings, now_local.date().isoformat(),
                int(research_cfg.get("lookback_days", 14)),
                int(research_cfg.get("focus_top_n", 6)))
            cfg = {**(settings.get("claude") or {}), **research_cfg}
            try:
                research = web_research(question, cfg, client=client)
                inputs["research_prompt"] = question
            except Exception as e:  # news is extra context; never lose the run over it
                print(f"warning: news research failed ({e}); continuing with signals only",
                      file=sys.stderr)
                inputs["research_error"] = str(e)
        prompt = build_user_prompt(signals, universe, holdings, risk, trades_left, headlines,
                                   session=session, research=research,
                                   stock_weight=stock_weight)
        inputs["prompt"] = prompt
        rec, meta = get_recommendation(prompt, settings.get("claude") or {}, client=client)
        checked = check_recommendation(rec, holdings, set(signals.index), risk, trades_left,
                                       reserved_weight=stock_weight)
        from .cost import run_cost
        meta["cost_estimate"] = run_cost(research.meta if research else None, meta,
                                         (settings.get("claude") or {}).get("pricing"))

    report_md = render_report(signals, universe, holdings, trades_left, rec, checked,
                              session=session, research=research,
                              cost=(meta or {}).get("cost_estimate"),
                              stock_weight=stock_weight)
    print(report_md)
    if not args.no_save:
        run_dir = save_run(settings.get("runs_dir", "runs"), report_md, signals, inputs,
                           rec, checked, meta, now=now_local, session=session,
                           research=research)
        print(f"Saved this run to {run_dir}/", file=sys.stderr)
    if not args.no_notify:
        from .notify import etf_summary, notify
        title, body = etf_summary(session, signals, checked, (meta or {}).get("cost_estimate"))
        notify(title, body, settings.get("notify") or {}, tags=["chart_with_upwards_trend"])
    return 0
