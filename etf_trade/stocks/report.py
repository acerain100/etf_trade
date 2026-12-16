"""Markdown summary for a stock review or check, and the saved run folder."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

from .risk import CheckedReview


def _p(x: Any, signed: bool = False) -> str:
    if x is None or pd.isna(x):
        return "n/a"
    return f"{x:+.1%}" if signed else f"{x:.1%}"


def _x(x: Any) -> str:
    return "n/a" if x is None or pd.isna(x) else f"{x:.1f}x"


def ranking_table(table: pd.DataFrame) -> str:
    lines = ["| Rank | Stock | Sector | Score | Screen | ROE | Op margin | FCF yield | Earn. yield "
             "| Rev growth | Net debt/EBITDA | 12m price |",
             "|---:|---|---|---:|---|---:|---:|---:|---:|---:|---:|---:|"]
    for t, r in table.iterrows():
        screen = "pass" if r["passes_screen"] else f"fail: {r['fails_screen']}"
        score = "n/a" if pd.isna(r["score"]) else f"{r['score']:+.2f}"
        rank = "" if pd.isna(r["rank"]) else str(int(r["rank"]))
        lines.append(
            f"| {rank} | {t} {r['name']} | {r['sector']} | {score} | {screen} | {_p(r['roe'])} | "
            f"{_p(r['operating_margin'])} | {_p(r['fcf_yield'])} | {_p(r['earnings_yield'])} | "
            f"{_p(r['revenue_growth'], True)} | {_x(r['net_debt_to_ebitda'])} | "
            f"{_p(r.get('ret_12m'), True)} |")
    return "\n".join(lines)


def _flags_section(flags: dict[str, list[str]]) -> list[str]:
    out = ["## Sell-rule flags", ""]
    if not flags:
        return out + ["None. No held stock trips a sell rule.", ""]
    for t, why in flags.items():
        out.append(f"- **{t}**: " + "; ".join(why))
    return out + [""]


def _holdings_line(stock_holdings: dict[str, float], etf_weight: float) -> str:
    held = ", ".join(f"{t} {w:.1%}" for t, w in stock_holdings.items()) or "none"
    return (f"Stocks now: {held} (total {sum(stock_holdings.values()):.1%}). "
            f"ETFs: {etf_weight:.1%} of the account.")


def render_review(table: pd.DataFrame, stock_holdings: dict[str, float], etf_weight: float,
                  flags: dict[str, list[str]], as_of: str, review=None,
                  checked: CheckedReview | None = None, research_used: bool = False,
                  cost: dict[str, float] | None = None) -> str:
    out = [f"# Long-term stock review, {as_of}", "",
           "Suggestions only. Nothing has been traded. Long-term picks: no need to act "
           "the same day, but check the price before placing any order.", "",
           _holdings_line(stock_holdings, etf_weight), ""]
    if review is not None and checked is not None:
        out += ["## Summary", "", review.summary, ""]
        if not research_used:
            out += ["_Claude did not read recent filings or news for this review._", ""]
        out += ["## Trades to consider", ""]
        if checked.trades:
            out += ["| Action | Stock | Now | Target | Change | Confidence | Why |",
                    "|---|---|---:|---:|---:|---|---|"]
            for tr in checked.trades:
                out.append(f"| {tr.action.upper()} | {tr.ticker} | {tr.current_weight:.1%} | "
                           f"{tr.target_weight:.1%} | {tr.change:+.1%} | {tr.confidence} | {tr.reason} |")
        else:
            out.append("No trades this quarter.")
        out.append("")
        held = [h for h in checked.holds if h["weight"] > 0]
        if held:
            out += ["## Holds", ""] + [f"- **{h['ticker']}** at {h['weight']:.1%}: {h['reason']}"
                                       for h in held] + [""]
        if checked.theses:
            out += ["## Theses and sell conditions", ""]
            for t, th in checked.theses.items():
                out.append(f"**{t}**: {th['thesis']}")
                out += [f"- Sell if: {c}" for c in th["sell_if"]]
                out.append(f"- Re-read within {th['review_in_months']} months")
                out.append("")
            out += ["After you place trades, update `stocks:` in `config/portfolio.yaml`, then run "
                    "`python -m etf_trade.stocks adopt <this run folder>` to save these theses.", ""]
        out += ["## Stock sleeve after these trades", ""]
        out += [f"- {t}: {w:.1%}" for t, w in checked.target_weights.items()] or ["- none"]
        out += [f"- Total in stocks: {checked.sleeve_weight:.1%}", ""]
        if checked.rejected:
            out += ["## Rejected by risk checks", ""]
            out += [f"- {r['ticker']} {r['action']} to {r['target_weight']:.1%}: {r['why']}"
                    for r in checked.rejected] + [""]
        if checked.unaddressed_flags:
            out += ["## Flags Claude did not address", "",
                    f"Decide these yourself: {', '.join(checked.unaddressed_flags)}.", ""]
        out += _flags_section(flags)
        if review.watchlist:
            out += ["## Watchlist", ""] + [f"- {w}" for w in review.watchlist] + [""]
        if review.risks:
            out += ["## What could go wrong", ""] + [f"- {r}" for r in review.risks] + [""]
    else:
        out += ["Ranking only (Claude was not called).", ""] + _flags_section(flags)
    out += ["## Fundamentals ranking", "", ranking_table(table), ""]
    if cost:
        out += [f"Estimated API cost of this review: ${cost['total_usd']:.2f} "
                f"(research ${cost['research_usd']:.2f}, picks ${cost['picks_usd']:.2f}).", ""]
    return "\n".join(out)


def render_check(table: pd.DataFrame, stock_holdings: dict[str, float], etf_weight: float,
                 theses: dict[str, dict[str, Any]], flags: dict[str, list[str]], as_of: str) -> str:
    out = [f"# Monthly stock check, {as_of}", "",
           "Code-only check of the sell rules; Claude was not called. A flag means "
           "\"decide now\", not \"sell\".", "", _holdings_line(stock_holdings, etf_weight), ""]
    out += _flags_section(flags)
    if stock_holdings:
        out += ["## Your sell conditions", "",
                "Re-read these against the latest news; the code cannot check them all.", ""]
        for t in stock_holdings:
            th = theses.get(t) or {}
            out.append(f"**{t}**: {th.get('thesis', '(no thesis)')}")
            out += [f"- Sell if: {c}" for c in th.get("sell_if", [])]
            out.append("")
    held = [t for t in stock_holdings if t in table.index]
    if held:
        out += ["## Held stocks in the ranking", "", ranking_table(table.loc[held]), ""]
    return "\n".join(out)


def save_run(runs_dir: str | Path, kind: str, report_md: str, table: pd.DataFrame,
             inputs: dict[str, Any], result: dict[str, Any] | None,
             now: datetime | None = None) -> Path:
    stamp = (now or datetime.now()).strftime("%Y-%m-%d_%H%M%S") + f"_{kind}"
    run_dir = Path(runs_dir) / stamp
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "report.md").write_text(report_md)
    table.to_csv(run_dir / "fundamentals.csv")
    (run_dir / "inputs.json").write_text(json.dumps(inputs, indent=2, default=str))
    if result is not None:
        (run_dir / "result.json").write_text(json.dumps(result, indent=2, default=str))
    return run_dir
