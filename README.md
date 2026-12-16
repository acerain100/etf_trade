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
3. Researches recent news with Claude's web search: Fed and rate news, economic
   data, tariffs and trade policy, regulation, and sector news for the top-ranked
   and held ETFs. The brief and its sources go into the report and the run log.
   Skip it with `--no-research`; if the search fails, the run carries on with
   signals only.
4. Sends the ranking, the research brief, your holdings and your risk rules to Claude
   (`claude-opus-5-5`), which returns target weights with a reason for each.
5. Checks every pick in code against the risk rules (position limit, no shorting,
   no leverage, cash floor, weekly trade limit, universe only). Picks that break a
   rule are listed as rejected, never as trades.
6. Prints a short summary with the estimated API cost of the run, and saves it
   under `runs/<timestamp>/`: `report.md`, `signals.csv`, `inputs.json`
   (including the exact prompts), `research.json` (brief, sources, searches) and
   `result.json` (Claude's answer, approved trades, rejections, token usage and
   cost).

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

Each run is labelled from the Central time: before the 8:30 AM open it is
`pre_open` (last close), during market hours `midday` (intraday prices), and
after the 3:00 PM close `after_close` (today's close). Weekends are skipped, and
a midday or after-close run is skipped when there are no prices for today (a
market holiday). `--force` runs anyway.

Other options: `--force`, `--prices-csv FILE` to use saved prices, `--portfolio FILE`,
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

## Notifications (phone and Mac)

After each ETF run, stock review and monthly stock check, the script can send a
short summary: the run type, the trades to consider and the cost. It sends the
summary to your phone through the free [ntfy](https://ntfy.sh) app (no account
needed) and as a Mac notification. A failed run also sends an alert.
Notifications are off by default, and a failed notification never stops a run.

**Phone (ntfy)**

1. Install **ntfy** on your phone: App Store (iPhone) or Google Play (Android).
2. In the etf_trade folder, create a private topic name:
   ```
   python -m etf_trade.notify --setup
   ```
   This saves a random topic such as `etf-trade-k3V9...` to `config/ntfy_topic`.
   That file is git-ignored. You can set the `ETF_TRADE_NTFY_TOPIC` environment
   variable instead.
3. In the ntfy app, tap **+**, paste the topic, leave the server as `ntfy.sh`,
   and tap **Subscribe**.
4. In `config/settings.yaml`, set `notify:` → `enabled: true`.
5. Send a test message: `python -m etf_trade.notify --test`

If the test prints `CERTIFICATE_VERIFY_FAILED`, update with `git pull` and
`pip install -r requirements.txt`. The notifier now uses the `certifi`
certificate bundle. If the error still appears, run the certificate installer
that comes with python.org's Python: in Finder, open Applications → Python 3.13
and double-click **Install Certificates.command**. The Terminal command is
`open "/Applications/Python 3.13/Install Certificates.command"`.

Anyone who knows the topic name can read its messages. The messages hold
tickers, weights and costs but no account details. Keep the topic private, and
run `--setup` again after deleting `config/ntfy_topic` if you want a new one.

**Mac**

Mac notifications use the built-in `osascript` command, so there is nothing to
install. The first time, macOS may ask whether to allow notifications from
**Script Editor**. If no banner appears, turn it on under System Settings →
Notifications → Script Editor. On other systems this channel does nothing. To
use only one channel, set `ntfy: enabled: false` or `mac: enabled: false`.

Add `--no-notify` to any run to skip notifications for that run.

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
- `research`: the web-search step (on by default), its search cap and lookback.
- `news`: older yfinance headline feed, off by default.
- `notify`: phone (ntfy) and Mac notifications, off by default.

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
