"""python -m etf_trade.stocks {review,check,adopt} [options]"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

from ..config import load_portfolio
from ..data import fetch_prices, load_prices_csv
from .fundamentals import fetch_fundamentals, load_fundamentals_csv
from .report import render_check, render_review, save_run
from .rules import check_sell_rules
from .scoring import build_table
from .theses import adopt, load_stock_holdings, load_theses, save_theses

TZ = ZoneInfo("America/Chicago")


def load_stock_settings(path: str | Path) -> dict:
    cfg = yaml.safe_load(Path(path).read_text())
    if not cfg.get("universe"):
        raise ValueError(f"{path}: 'universe' must list at least one stock")
    return cfg


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="etf_trade.stocks",
                                 description="Long-term individual stock picks (recommend only).")
    sub = ap.add_subparsers(dest="command", required=True)

    def common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--config", default="config/stocks.yaml")
        p.add_argument("--portfolio", default="config/portfolio.yaml",
                       help="holdings YAML: ETFs under holdings:, stocks under stocks:")
        p.add_argument("--fundamentals-csv", help="use saved fundamentals instead of downloading")
        p.add_argument("--prices-csv", help="use saved prices instead of downloading")
        p.add_argument("--no-save", action="store_true", help="do not write a run folder")
        p.add_argument("--no-notify", action="store_true",
                       help="do not send phone or Mac notifications for this run")
        p.add_argument("--settings", default="config/settings.yaml",
                       help="main settings file (its notify: section is used)")

    r = sub.add_parser("review", help="quarterly review with Claude")
    common(r)
    r.add_argument("--no-claude", action="store_true", help="ranking and sell-rule flags only")
    r.add_argument("--no-research", action="store_true",
                   help="skip the web research step (cheaper; Claude sees only the numbers)")
    c = sub.add_parser("check", help="monthly code-only check of the sell rules")
    common(c)
    a = sub.add_parser("adopt", help="save the theses from a review run for stocks you now hold")
    a.add_argument("run_dir")
    a.add_argument("--config", default="config/stocks.yaml")
    a.add_argument("--portfolio", default="config/portfolio.yaml")
    return ap


def main(argv: list[str] | None = None, client=None, now: datetime | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        return _main(args, client, now)
    except Exception as e:
        if not getattr(args, "no_notify", False):
            from ..notify import load_notify_config, notify
            notify(f"Stock {args.command} failed", f"{type(e).__name__}: {e}"[:300],
                   load_notify_config(getattr(args, "settings", "config/settings.yaml")),
                   tags=["warning"], priority=4)
        raise


def _main(args: argparse.Namespace, client=None, now: datetime | None = None) -> int:
    cfg = load_stock_settings(args.config)
    now = now or datetime.now(TZ)
    today = now.date()
    stock_holdings = load_stock_holdings(args.portfolio)
    theses_path = cfg.get("theses_file", "journal/stock_theses.yaml")
    theses = load_theses(theses_path)

    if args.command == "adopt":
        result = json.loads((Path(args.run_dir) / "result.json").read_text())
        new, notes = adopt(result.get("proposed_theses") or {}, stock_holdings, theses,
                           result.get("prices") or {}, today)
        save_theses(theses_path, new)
        print("\n".join(notes) or "nothing to change")
        print(f"Saved {len(new)} theses to {theses_path}")
        return 0

    universe = cfg["universe"]
    etf_weight = sum(load_portfolio(args.portfolio).values())
    if etf_weight + sum(stock_holdings.values()) > 1.0001:
        raise ValueError(f"{args.portfolio}: ETFs and stocks add up to more than 100%")
    tickers = list(dict.fromkeys(list(universe) + list(stock_holdings)))
    fund = (load_fundamentals_csv(args.fundamentals_csv, universe) if args.fundamentals_csv
            else fetch_fundamentals({t: universe.get(t, {}) for t in tickers}))
    prices = (load_prices_csv(args.prices_csv) if args.prices_csv
              else fetch_prices(tickers, cfg.get("prices_history_period", "2y")))
    table = build_table(fund, prices, cfg)
    as_of = today.isoformat()
    flags = check_sell_rules(table, stock_holdings, theses, cfg.get("sell_rules") or {}, today)
    inputs = {"command": args.command, "run_time": now.isoformat(), "settings": cfg,
              "stock_holdings": stock_holdings, "etf_weight": etf_weight, "theses": theses,
              "flags": flags}

    if args.command == "check":
        md = render_check(table, stock_holdings, etf_weight, theses, flags, as_of)
        result = None
    else:
        review = checked = None
        result = None
        research_used = False
        if not args.no_claude:
            from .recommend import (build_decision_prompt, build_research_prompt, candidates,
                                    get_review, run_research)
            from .risk import check_review
            if client is None:
                import anthropic
                client = anthropic.Anthropic()
            claude_cfg = cfg.get("claude") or {}
            research_cfg = claude_cfg.get("research") or {}
            notes, brief = None, None
            if research_cfg.get("enabled", True) and not args.no_research:
                names = candidates(table, stock_holdings, int(research_cfg.get("top_candidates", 12)))
                rprompt = build_research_prompt(table, names, as_of)
                inputs["research_prompt"] = rprompt
                try:
                    brief = run_research(rprompt, claude_cfg, client)
                except Exception as e:  # research is optional; never lose the review over it
                    print(f"warning: research failed ({e}); continuing with the numbers only",
                          file=sys.stderr)
                    inputs["research_error"] = str(e)
                if brief and brief.text:
                    notes = brief.text + ("\n\nSources:\n" + brief.sources_block()
                                          if brief.sources else "")
                    research_used = True
            prompt = build_decision_prompt(table, stock_holdings, etf_weight, theses, flags,
                                           cfg["risk"], as_of, notes)
            inputs["prompt"] = prompt
            review, meta = get_review(prompt, claude_cfg, client)
            checked = check_review(review, stock_holdings, table, cfg["risk"], etf_weight, flags)
            last = table["last_price"] if "last_price" in table else table["price"]
            from ..cost import run_cost
            cost = run_cost(brief.meta if brief else None, meta, claude_cfg.get("pricing"))
            result = {
                "claude": {"research": brief.meta if brief else None, "review": meta},
                "cost_estimate": cost,
                "research": brief.to_dict() if brief else None,
                "review": review.model_dump(),
                "approved_trades": [asdict(t) for t in checked.trades],
                "holds": checked.holds,
                "rejected": checked.rejected,
                "unaddressed_flags": checked.unaddressed_flags,
                "target_weights": checked.target_weights,
                "proposed_theses": checked.theses,
                "prices": {t: float(v) for t, v in last.dropna().items()},
            }
        md = render_review(table, stock_holdings, etf_weight, flags, as_of, review, checked,
                           research_used, cost=(result or {}).get("cost_estimate"))

    print(md)
    if not args.no_save:
        run_dir = save_run(cfg.get("runs_dir", "runs/stocks"), args.command, md, table,
                           inputs, result, now=now)
        print(f"Saved this run to {run_dir}/", file=sys.stderr)
    if not args.no_notify:
        from ..notify import load_notify_config, notify, stock_check_summary, stock_review_summary
        if args.command == "check":
            title, body = stock_check_summary(flags)
        else:
            title, body = stock_review_summary(checked, (result or {}).get("cost_estimate"), flags)
        notify(title, body, load_notify_config(args.settings), tags=["bar_chart"])
    return 0
