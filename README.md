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

Each run is either `pre_open` or `midday`. By default (`--session auto`) the
script picks from the Central time: before 10:00 AM is pre-open, later is midday.
Weekends are skipped, and a midday run is skipped when there are no prices for
today (a market holiday). `--force` runs anyway.

Other options: `--session pre_open|midday`, `--force`, `--prices-csv FILE` to use saved prices, `--portfolio FILE`,
`--journal FILE`, `--no-save`.

After you place trades:

1. Update `config/portfolio.yaml` with your new weights (0.10 = 10%).
2. Add one row per order to `journal/trades.csv`
   (`date,ticker,side,quantity,price,note`). The weekly trade limit counts these.

## Scheduling

The computer has to be on and awake at run time. Output goes to `runs/` and a
log to `logs/scheduled.log`.

**macOS / Linux (cron).** Run `crontab -e` and add (times are the computer's
local time; these assume it is set to Central):

```
45 7  * * 1-5  /path/to/etf_trade/scripts/run_scheduled.sh pre_open
30 11 * * 1-5  /path/to/etf_trade/scripts/run_scheduled.sh midday
```

On macOS, cron can't see your Claude sign-in from `ant auth login` in some
setups; if the log shows an authentication error, put `export
ANTHROPIC_API_KEY=...` in a file outside the repo and `source` it at the top of
`run_scheduled.sh`.

**Windows (Task Scheduler).** In PowerShell, from the repo folder:

```powershell
$ps = "powershell -ExecutionPolicy Bypass -File `"$PWD\scripts\run_scheduled.ps1`""
schtasks /Create /TN "ETF pre-open" /SC WEEKLY /D MON,TUE,WED,THU,FRI /ST 07:45 /TR "$ps -Session pre_open"
schtasks /Create /TN "ETF midday"   /SC WEEKLY /D MON,TUE,WED,THU,FRI /ST 11:30 /TR "$ps -Session midday"
```

## Long-term stocks

A separate, slower part for individual companies held for years (the
"satellite" next to the ETF core). Plan and rules: `docs/long_term_stocks.md`.
Settings, the 48-stock list and limits: `config/stocks.yaml`.

```bash
python -m etf_trade.stocks review              # quarterly: research + Claude picks
python -m etf_trade.stocks review --no-research   # cheaper: numbers only
python -m etf_trade.stocks review --no-claude  # fundamentals ranking and flags only
python -m etf_trade.stocks check               # monthly: sell-rule flags, no Claude
python -m etf_trade.stocks adopt runs/stocks/<run folder>   # after you trade
```

Put the stocks you hold under `stocks:` in `config/portfolio.yaml`. Runs are
saved under `runs/stocks/`, theses in `journal/stock_theses.yaml`. Offline
options: `--fundamentals-csv FILE`, `--prices-csv FILE`.

Schedule (cron, 6 PM on the 22nd):

```
0 18 22 2,5,8,11 *              /path/to/etf_trade/scripts/run_stocks.sh review
0 18 22 1,3,4,6,7,9,10,12 *     /path/to/etf_trade/scripts/run_stocks.sh check
```

## Configuration

Everything lives in `config/settings.yaml`:

- `universe`: the ETF list (24 liquid funds across broad market, international,
  sectors, bonds, gold and commodities). Add or remove freely.
- `signals`: windows and the score weights.
- `risk`: position limit, weekly trades, cash floor. Values marked
  `PLACEHOLDER` are guesses until you decide.
- `cadence`: two runs per trading day, pre-open (7:45 AM Central) and midday
  (11:30 AM Central). The midday run uses today's intraday prices.
- `account`: broker, account type and size, still open.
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
