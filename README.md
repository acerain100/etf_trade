# etf_trade

An ETF trading assistant, built in phases.

- **Phase 1 (now):** a script ranks a list of ETFs and asks Claude for trade
  recommendations. You read the summary and place any trades yourself.
- **Phase 2 (later):** after the picks have a track record, the agent places
  orders through a broker within hard limits.

## What a run does

1. Downloads about 2 years of daily prices for the ETFs in `config/settings.yaml`
   (yfinance).
2. Computes signals for each ETF: 3, 6 and 12 month momentum (12 month skips the
   latest month), price vs its 200-day average, and 3 month volatility. These are
   combined into one score and ranked.
3. Sends the ranking, your current holdings and your risk rules to Claude
   (`claude-opus-5-5`), which returns target weights with a reason for each.
4. Checks every pick in code against the risk rules (position limit, no shorting,
   no leverage, cash floor, weekly trade limit, universe only). Picks that break a
   rule are listed as rejected, never as trades.
5. Prints a short summary and saves the run under `runs/<timestamp>/`:
   `report.md`, `signals.csv`, `inputs.json` (including the exact prompt) and
   `result.json` (Claude's answer, approved trades, rejections).

## Setup

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
ant auth login   # or set ANTHROPIC_API_KEY
```

## Daily use

```bash
python -m etf_trade                # full run with Claude
python -m etf_trade --no-claude    # signal ranking only, no API call
```

Other options: `--prices-csv FILE` to use saved prices, `--portfolio FILE`,
`--journal FILE`, `--no-save`.

After you place trades:

1. Update `config/portfolio.yaml` with your new weights (0.10 = 10%).
2. Add one row per order to `journal/trades.csv`
   (`date,ticker,side,quantity,price,note`). The weekly trade limit counts these.

## Configuration

Everything lives in `config/settings.yaml`:

- `universe`: the ETF list (24 liquid funds across broad market, international,
  sectors, bonds, gold and commodities). Add or remove freely.
- `signals`: windows and the score weights.
- `risk`: position limit, weekly trades, cash floor. Values marked
  `PLACEHOLDER` are guesses until you decide.
- `account`, `cadence`: broker, account type, size and schedule, all still open.
- `claude`: model, effort, and server-side fallback if a request is declined.
- `news`: off by default; turn on to send recent headlines for the top-ranked
  ETFs to Claude.

## Tests

```bash
python -m pytest
```

Tests use synthetic prices and a fake API server, so they need no network or key.

## Not built yet

- Trade journal scorecard (picks vs your trades vs holding SPY).
- Backtesting the ranking (vectorbt or backtrader).
- Broker interface with paper trading (for example Alpaca), then phase 2.

These recommendations are not financial advice. Check prices before placing any order.
