# Long-term stock picks: plan

Added 2026-12-16. Recommend-only, like the ETF part: Claude suggests and you
place every trade yourself.

## Shape: core and satellite

- **Core:** broad ETFs, ranked twice a day by `python -m etf_trade`.
- **Satellite:** a handful of individual companies held for years, reviewed
  quarterly by `python -m etf_trade.stocks`. Kept apart from the ETF run: the
  ETF run counts the stock weights toward 100% but never trades them.

## Limits (enforced in code, `config/stocks.yaml`)

| Limit | Default | Status |
|---|---|---|
| All stocks together | 25% of the account | placeholder |
| One stock | 5% | placeholder |
| One sector | 10% | placeholder |
| New stocks per review | 3 | placeholder |
| Cash | ETFs + stocks + cash = 100%; a stock buy needs free cash | fixed |

A stock can only be bought or added if it passes the fundamentals screen:
market cap of at least $10B, positive free cash flow, net debt/EBITDA of at most
3.5x (skipped for financials), and return on equity of at least 8%.

## Universe

A starter list of 48 large US-listed companies (`config/stocks.yaml`): the
40-name list Fenglin chose plus 8 more pharmaceutical companies, with pharma as
its own sector so it gets its own 10% cap. Being on the list is not a buy
signal.

## Signals: fundamentals, not momentum

Each stock gets a score from four factors (cross-sectional z-scores, clipped at
±3):

| Factor | Weight | Metrics |
|---|---|---|
| Quality | 35% | return on equity, operating margin, free cash flow margin |
| Value | 25% | earnings yield (1/PE), free cash flow yield |
| Growth | 25% | revenue growth, earnings growth (latest year over year) |
| Safety | 15% | net debt/EBITDA, debt/equity (lower is better; skipped for financials) |

Price is context only (12-month return, distance from the 1-year high).

## What Claude does

1. **Research:** with web search (the same helper as the ETF news research,
   `etf_trade/research.py`), Claude reads the latest earnings
   releases, 10-K/10-Q filings and recent news for the top 12 names that pass
   the screen plus everything you hold, and writes dated notes with sources.
   Turn off with `--no-research` or `claude.research.enabled: false`.
2. **Decision:** Claude gets the table, the notes, your holdings and theses, the
   sell-rule flags and the limits, and returns picks in a fixed format. Each
   stock to own comes with a two-to-three sentence **thesis** and two to four
   concrete **sell conditions**.
3. **Risk check:** code rejects anything over a limit, any buy that fails the
   screen and any pick without a thesis. Rejections are listed, never shown as
   trades.

## Sell rules (code, every review and monthly check)

A flag forces a decision (hold, trim or sell); it never sells by itself.

- the stock no longer passes the screen
- its score falls into the bottom 25% of the list
- price is down 30% or more from your entry price
- the position grew past 7.5% of the account (trim)
- the thesis is older than about 13 months, or its review date passed

## Cadence

- **Quarterly review** (Claude): the 22nd of Feb, May, Aug and Nov, a few
  weeks after quarter end when most companies have reported.
- **Monthly check** (code only, free): the 22nd of the other months. It lists
  flags and reprints your sell conditions to re-read against the news.

## Workflow

1. `python -m etf_trade.stocks review` and read `runs/stocks/<date>_review/report.md`.
2. Place any trades you agree with.
3. Update `stocks:` in `config/portfolio.yaml`.
4. `python -m etf_trade.stocks adopt runs/stocks/<date>_review` saves the
   theses and entry prices to `journal/stock_theses.yaml`.
5. Log each order in `journal/trades.csv` as with ETFs.

## Data

- Fundamentals: yfinance (`Ticker.info`), free but unofficial; values can be
  missing or stale. A missing metric is treated as neutral in the score, and
  a missing screen value fails the screen.
- Filings and news: Claude's web search, which reads SEC filings and company
  releases directly.
- Possible upgrade: SEC EDGAR XBRL data for multi-year fundamentals.

## Still open

- Confirm the placeholder limits and review dates above.
- Broker, account type and size (shared with the ETF part).
- Taxes: long-term holdings in a taxable account favor fewer sells; worth
  deciding before the first review.
