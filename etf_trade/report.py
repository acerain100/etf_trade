"""Write the daily summary and save each run's exact inputs and outputs."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

from .risk import CheckedRecommendation


def _pct(x: float | None) -> str:
    if x is None or pd.isna(x):
        return "n/a"
    return f"{x:+.1%}"


def signals_table(signals: pd.DataFrame, universe: dict[str, dict[str, str]], top: int | None = None) -> str:
    lines = ["| Rank | ETF | Name | 3m | 6m | 12m | vs 200d | Vol | Score |",
             "|---:|---|---|---:|---:|---:|---:|---:|---:|"]
    df = signals if top is None else signals.head(top)
    for t, r in df.iterrows():
        lines.append(
            f"| {r['rank']} | {t} | {universe.get(t, {}).get('name', '')} | "
            f"{_pct(r['mom_3m'])} | {_pct(r['mom_6m'])} | {_pct(r['mom_12m'])} | "
            f"{_pct(r['trend'])} | {r['volatility']:.1%} | {r['score']:+.2f} |"
        )
    return "\n".join(lines)


def render_report(
    signals: pd.DataFrame,
    universe: dict[str, dict[str, str]],
    holdings: dict[str, float],
    trades_left: int,
    rec=None,
    checked: CheckedRecommendation | None = None,
    session: str = "pre_open",
    stock_weight: float = 0.0,
) -> str:
    as_of = signals["as_of"].max()
    label = "Midday" if session == "midday" else "Pre-open"
    basis = "intraday prices" if session == "midday" else "close"
    out = [f"# {label} ETF recommendations, {basis} of {as_of}", ""]
    out.append("These are suggestions only. Nothing has been traded. "
               "Check prices before placing any order.")
    out.append("")
    if rec is not None and checked is not None:
        out += ["## Market view", "", rec.market_view, ""]
        out += ["## Trades to consider", ""]
        if checked.trades:
            out += ["| Action | ETF | Now | Target | Change | Confidence | Why |",
                    "|---|---|---:|---:|---:|---|---|"]
            for tr in checked.trades:
                out.append(f"| {tr.action.upper()} | {tr.ticker} | {tr.current_weight:.1%} | "
                           f"{tr.target_weight:.1%} | {tr.change:+.1%} | {tr.confidence} | {tr.reason} |")
        else:
            out.append("No trades today.")
        out.append("")
        if checked.holds:
            out += ["## Holds", ""]
            for h in checked.holds:
                out.append(f"- **{h['ticker']}** at {h['weight']:.1%}: {h['reason']}")
            out.append("")
        out += ["## Target portfolio after these trades", ""]
        for t, w in checked.target_weights.items():
            out.append(f"- {t}: {w:.1%}")
        if stock_weight > 0:
            out.append(f"- Individual stocks (not traded here): {stock_weight:.1%}")
        out.append(f"- Cash: {checked.cash_weight:.1%}")
        out.append("")
        if checked.rejected:
            out += ["## Rejected by risk checks", ""]
            for r in checked.rejected:
                out.append(f"- {r['ticker']} {r['action']} to {r['target_weight']:.1%}: {r['why']}")
            out.append("")
        if rec.risks:
            out += ["## What could go wrong", ""] + [f"- {x}" for x in rec.risks] + [""]
    else:
        out += ["Signals only (Claude was not called).", ""]
    out += [f"Trades left this week: {trades_left}. "
            f"Current holdings: {', '.join(f'{t} {w:.0%}' for t, w in holdings.items()) or 'all cash'}.", ""]
    out += ["## Signal ranking", "", signals_table(signals, universe), ""]
    return "\n".join(out)


def save_run(
    runs_dir: str | Path,
    report_md: str,
    signals: pd.DataFrame,
    inputs: dict[str, Any],
    rec=None,
    checked: CheckedRecommendation | None = None,
    meta: dict[str, Any] | None = None,
    now: datetime | None = None,
    session: str = "pre_open",
) -> Path:
    stamp = (now or datetime.now()).strftime("%Y-%m-%d_%H%M%S") + f"_{session}"
    run_dir = Path(runs_dir) / stamp
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "report.md").write_text(report_md)
    signals.to_csv(run_dir / "signals.csv")
    (run_dir / "inputs.json").write_text(json.dumps(inputs, indent=2, default=str))
    if rec is not None:
        result = {
            "claude": meta,
            "recommendation": rec.model_dump(),
            "approved_trades": [vars(t) for t in checked.trades] if checked else [],
            "holds": checked.holds if checked else [],
            "rejected": checked.rejected if checked else [],
            "target_weights": checked.target_weights if checked else {},
            "cash_weight": checked.cash_weight if checked else None,
        }
        (run_dir / "result.json").write_text(json.dumps(result, indent=2, default=str))
    return run_dir
