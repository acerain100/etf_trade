"""Long-term stock module: screen, score, sell rules, risk checks, and a full
review against a fake API server. Synthetic data only; no network or key."""
import json
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx2 as httpx
import numpy as np
import pandas as pd
import pytest
import yaml

import anthropic
from etf_trade.risk import check_recommendation
from etf_trade.recommend import Pick, Recommendation
from etf_trade.stocks.cli import load_stock_settings, main
from etf_trade.stocks.fundamentals import metrics_from_info
from etf_trade.stocks.recommend import StockPick, StockReview
from etf_trade.stocks.risk import check_review
from etf_trade.stocks.rules import check_sell_rules
from etf_trade.stocks.scoring import build_table

CT = ZoneInfo("America/Chicago")
REVIEW_DAY = datetime(2027, 2, 22, 18, 0, tzinfo=CT)

# ticker: (sector, mcap, roe, op_margin, fcf_margin, d/e, nd/ebitda, rev_g, eps_g, earn_y, fcf_y, fcf)
ROWS = {
    "MSFT": ("Technology", 3.0e12, 0.35, 0.45, 0.30, 0.3, 0.2, 0.15, 0.18, 0.030, 0.025, 7e10),
    "AAPL": ("Technology", 3.2e12, 0.90, 0.30, 0.25, 1.5, 0.5, 0.05, 0.08, 0.032, 0.030, 1e11),
    "NVDA": ("Technology", 3.0e12, 0.80, 0.60, 0.45, 0.2, -0.5, 0.60, 0.70, 0.025, 0.020, 6e10),
    "KO": ("Consumer staples", 2.8e11, 0.40, 0.29, 0.20, 1.6, 2.5, 0.03, 0.04, 0.042, 0.035, 9e9),
    "PFE": ("Pharmaceuticals", 1.6e11, 0.05, 0.10, -0.02, 0.8, 4.5, -0.10, -0.40, 0.090, -0.01, -2e9),
    "LLY": ("Pharmaceuticals", 7.0e11, 0.60, 0.40, 0.15, 2.0, 1.5, 0.30, 0.60, 0.020, 0.010, 7e9),
    "JPM": ("Financials", 6.0e11, 0.16, 0.40, 0.25, 2.5, 9.0, 0.08, 0.10, 0.075, 0.050, 3e10),
    "XOM": ("Energy", 4.5e11, 0.15, 0.15, 0.10, 0.2, 0.3, -0.05, -0.15, 0.075, 0.070, 3e10),
}
COLS = ["sector", "market_cap", "roe", "operating_margin", "fcf_margin", "debt_to_equity",
        "net_debt_to_ebitda", "revenue_growth", "earnings_growth", "earnings_yield",
        "fcf_yield", "free_cashflow"]


@pytest.fixture
def cfg() -> dict:
    c = load_stock_settings("config/stocks.yaml")
    c["universe"] = {t: {"name": t, "sector": v[0]} for t, v in ROWS.items()}
    return c


@pytest.fixture
def fundamentals() -> pd.DataFrame:
    df = pd.DataFrame.from_dict({t: dict(zip(COLS, v)) for t, v in ROWS.items()}, orient="index")
    df.index.name = "ticker"
    df["name"] = df.index
    df["gross_margin"] = 0.5
    df["price"] = 100.0
    return df


@pytest.fixture
def stock_prices() -> pd.DataFrame:
    rng = np.random.default_rng(1)
    idx = pd.bdate_range("2025-01-01", "2027-02-19")
    data = {t: 100 * np.exp(np.cumsum(rng.normal(0.0003, 0.012, len(idx)))) for t in ROWS}
    data["PFE"] = np.linspace(100, 55, len(idx))  # steady decline
    return pd.DataFrame(data, index=idx)


@pytest.fixture
def table(fundamentals, stock_prices, cfg) -> pd.DataFrame:
    return build_table(fundamentals, stock_prices, cfg)


def pick(t, action, w, thesis="Durable franchise with high returns.", sell_if=("Margin falls",),
         conf="high"):
    return StockPick(ticker=t, action=action, target_weight=w, confidence=conf, reason="test",
                     thesis=thesis, sell_if=list(sell_if), review_in_months=12)


def test_metrics_from_yfinance_info():
    m = metrics_from_info({"marketCap": 1e12, "totalRevenue": 2e11, "freeCashflow": 5e10,
                           "ebitda": 1e11, "totalDebt": 8e10, "totalCash": 3e10,
                           "forwardPE": 25, "debtToEquity": 150.0, "returnOnEquity": 0.3})
    assert m["fcf_margin"] == pytest.approx(0.25)
    assert m["debt_to_equity"] == pytest.approx(1.5)
    assert m["net_debt_to_ebitda"] == pytest.approx(0.5)
    assert m["earnings_yield"] == pytest.approx(0.04)
    assert m["fcf_yield"] == pytest.approx(0.05)
    assert np.isnan(metrics_from_info({})["roe"])


def test_screen_and_score(table):
    assert not table.at["PFE", "passes_screen"]
    assert "free cash flow not positive" in table.at["PFE", "fails_screen"]
    assert "return on equity below minimum" in table.at["PFE", "fails_screen"]
    # Banks skip the leverage test and the safety factor.
    assert table.at["JPM", "passes_screen"]
    assert np.isnan(table.at["JPM", "f_safety"])
    assert table.index[0] in {"NVDA", "MSFT"}
    assert table.index[-1] == "PFE"
    assert table.at["PFE", "ret_12m"] < 0


def test_sell_rules(table, cfg):
    holdings = {"PFE": 0.03, "MSFT": 0.08, "KO": 0.03}
    theses = {
        "PFE": {"thesis": "x", "sell_if": [], "entry_price": 100.0, "written": "2026-12-01"},
        "MSFT": {"thesis": "x", "sell_if": [], "entry_price": 1.0, "written": "2025-01-01",
                 "review_by": "2026-06-01"},
    }
    flags = check_sell_rules(table, holdings, theses, cfg["sell_rules"], date(2027, 2, 22))
    assert any("fails the fundamentals screen" in f for f in flags["PFE"])
    assert any("bottom 25%" in f for f in flags["PFE"])
    assert any("from your entry price" in f for f in flags["PFE"])
    assert any("consider trimming" in f for f in flags["MSFT"])
    assert any("days old" in f for f in flags["MSFT"])
    assert any("review date" in f for f in flags["MSFT"])
    assert "no written thesis; run `adopt` after a review or write one" in flags["KO"]


def test_risk_limits(table, cfg):
    review = StockReview(summary="s", watchlist=[], risks=[], picks=[
        pick("PFE", "sell", 0.0, thesis="", sell_if=()),
        pick("MSFT", "buy", 0.05),
        pick("NVDA", "buy", 0.05),             # Technology would be 15% > 10%
        pick("AAPL", "add", 0.06),             # above 5% per stock
        pick("KO", "buy", 0.04, sell_if=()),   # no sell condition
        pick("XOM", "buy", 0.04, conf="low"),
        pick("JPM", "buy", 0.04, conf="medium"),
        pick("LLY", "buy", 0.04, conf="low"),  # fourth new name
        pick("TSLA", "buy", 0.02),             # not in universe
    ])
    checked = check_review(review, {"PFE": 0.03, "AAPL": 0.02}, table, cfg["risk"], etf_weight=0.5,
                           flags={"PFE": ["x"], "KO": ["y"]})
    approved = [(t.ticker, t.action) for t in checked.trades]
    assert approved == [("PFE", "sell"), ("MSFT", "buy"), ("JPM", "buy"), ("XOM", "buy")]
    why = {r["ticker"]: r["why"] for r in checked.rejected}
    assert why["NVDA"] == "Technology would be 12.0% of the account, above the 10% cap"
    assert "per-stock limit" in why["AAPL"]
    assert "thesis" in why["KO"]
    assert "only 3 new stocks" in why["LLY"]
    assert "not in the stock universe" in why["TSLA"]
    assert checked.sleeve_weight == pytest.approx(0.15)
    assert set(checked.theses) == {"MSFT", "JPM", "XOM"}
    assert checked.unaddressed_flags == []


def test_buy_needs_screen_pass_and_cash(table, cfg):
    review = StockReview(summary="s", watchlist=[], risks=[], picks=[
        pick("PFE", "buy", 0.03), pick("MSFT", "buy", 0.05)])
    checked = check_review(review, {}, table, cfg["risk"], etf_weight=0.97)
    why = {r["ticker"]: r["why"] for r in checked.rejected}
    assert "fails the fundamentals screen" in why["PFE"]
    assert "sell some ETFs first" in why["MSFT"]
    assert checked.trades == []


def test_etf_run_reserves_stock_sleeve(risk_cfg):
    rec = Recommendation(market_view="m", cash_weight=0.0, risks=[], news_factors=[], picks=[
        Pick(ticker="SPY", action="buy", target_weight=0.2, confidence="high", reason="r"),
        Pick(ticker="QQQ", action="buy", target_weight=0.2, confidence="medium", reason="r")])
    checked = check_recommendation(rec, {"IEF": 0.5}, {"SPY", "QQQ", "IEF"}, risk_cfg, 5,
                                   reserved_weight=0.2)
    assert [t.ticker for t in checked.trades] == ["SPY"]
    assert "leverage" in checked.rejected[0]["why"]
    assert checked.cash_weight == pytest.approx(0.1)


# --- End to end with a fake API server -----------------------------------------

REVIEW_ANSWER = {
    "summary": "Quality names lead; Pfizer's cash flow turned negative.",
    "picks": [
        {"ticker": "PFE", "action": "sell", "target_weight": 0.0, "confidence": "high",
         "reason": "Fails the screen: negative free cash flow.", "thesis": "", "sell_if": [],
         "review_in_months": 3},
        {"ticker": "MSFT", "action": "buy", "target_weight": 0.05, "confidence": "high",
         "reason": "Top quality and growth, modest leverage.",
         "thesis": "Cloud and software franchise compounding at high margins.",
         "sell_if": ["Azure growth below 15% for two quarters", "Operating margin below 35%"],
         "review_in_months": 12},
        {"ticker": "AAPL", "action": "buy", "target_weight": 0.08, "confidence": "low",
         "reason": "Too big on purpose, to test the cap.", "thesis": "t", "sell_if": ["s"],
         "review_in_months": 12},
    ],
    "watchlist": ["NVDA: wait for a lower valuation"],
    "risks": ["A recession would hit earnings growth."],
}


def fake_client(captured: list):
    research_calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        captured.append({"headers": dict(request.headers), "body": body})
        base = {"id": f"msg_{len(captured)}", "type": "message", "role": "assistant",
                "model": "claude-opus-5-5", "stop_sequence": None,
                "usage": {"input_tokens": 1000, "output_tokens": 300}}
        if "tools" in body:  # research step
            research_calls["n"] += 1
            if research_calls["n"] == 1:
                return httpx.Response(200, json={**base, "stop_reason": "pause_turn",
                                                 "content": [{"type": "text", "text": "MSFT: Q2 revenue +16% (10-Q, 2027-01-28)."}]})
            return httpx.Response(200, json={**base, "stop_reason": "end_turn",
                                             "content": [{"type": "text", "text": "PFE: guidance cut (release, 2027-02-03)."}]})
        return httpx.Response(200, json={**base, "stop_reason": "end_turn",
                                         "content": [{"type": "text", "text": json.dumps(REVIEW_ANSWER)}]})
    return anthropic.Anthropic(api_key="test",
                               http_client=httpx.Client(transport=httpx.MockTransport(handler)))


@pytest.fixture
def files(tmp_path, fundamentals, stock_prices, cfg):
    cfg = dict(cfg)
    cfg["runs_dir"] = str(tmp_path / "runs")
    cfg["theses_file"] = str(tmp_path / "theses.yaml")
    (tmp_path / "stocks.yaml").write_text(yaml.safe_dump(cfg))
    (tmp_path / "portfolio.yaml").write_text(
        yaml.safe_dump({"holdings": {"SPY": 0.6}, "stocks": {"PFE": 0.03}}))
    fundamentals.reset_index().to_csv(tmp_path / "fund.csv", index=False)
    stock_prices.to_csv(tmp_path / "prices.csv")
    return tmp_path


def args(tmp: Path, command: str, *extra: str) -> list[str]:
    return [command, "--config", str(tmp / "stocks.yaml"), "--portfolio", str(tmp / "portfolio.yaml"),
            "--fundamentals-csv", str(tmp / "fund.csv"), "--prices-csv", str(tmp / "prices.csv"), *extra]


def test_full_review_then_adopt(files, capsys):
    captured: list = []
    assert main(args(files, "review"), client=fake_client(captured), now=REVIEW_DAY) == 0

    research1, research2, decision = (c["body"] for c in captured)
    assert [t["type"] for t in research1["tools"]] == ["web_search_20260318"]
    assert research1["system"].startswith("You are an equity research assistant")
    assert research1["tools"][0]["max_uses"] == 20
    assert "PFE (PFE)" in research1["messages"][0]["content"]
    # pause_turn: the paused response is sent back unchanged to resume.
    assert research2["messages"][1]["role"] == "assistant"
    assert decision["output_config"]["format"]["type"] == "json_schema"
    assert decision["thinking"] == {"type": "adaptive"}
    assert decision["fallbacks"] == "default"
    assert "server-side-fallback-2026-07-01" in captured[2]["headers"]["anthropic-beta"]
    prompt = decision["messages"][0]["content"]
    assert "Q2 revenue +16%" in prompt and "guidance cut" in prompt
    assert '"room_left_for_stocks": 0.25' in prompt
    assert "fails the fundamentals screen" in prompt  # PFE flag reached Claude

    report = capsys.readouterr().out
    assert "| SELL | PFE |" in report and "| BUY | MSFT |" in report
    assert "Estimated API cost of this review: $" in report
    assert "AAPL buy to 8.0%: target 8.0% is above the 5% per-stock limit" in report
    assert "Sell if: Azure growth below 15% for two quarters" in report

    run_dir = next((files / "runs").iterdir())
    assert run_dir.name == "2027-02-22_180000_review"
    result = json.loads((run_dir / "result.json").read_text())
    assert result["target_weights"] == {"MSFT": 0.05}
    assert set(result["proposed_theses"]) == {"MSFT"}

    # You buy MSFT and sell PFE, update the portfolio, then adopt the theses.
    (files / "portfolio.yaml").write_text(yaml.safe_dump({"holdings": {"SPY": 0.6},
                                                          "stocks": {"MSFT": 0.05}}))
    assert main(["adopt", str(run_dir), "--config", str(files / "stocks.yaml"),
                 "--portfolio", str(files / "portfolio.yaml")], now=REVIEW_DAY) == 0
    theses = yaml.safe_load((files / "theses.yaml").read_text())
    assert theses["MSFT"]["entry_price"] == pytest.approx(result["prices"]["MSFT"], abs=0.01)
    assert theses["MSFT"]["review_by"] == "2028-02-22"
    assert len(theses["MSFT"]["sell_if"]) == 2


def test_review_without_research(files):
    captured: list = []
    assert main(args(files, "review", "--no-research", "--no-save"), client=fake_client(captured),
                now=REVIEW_DAY) == 0
    assert len(captured) == 1 and "tools" not in captured[0]["body"]


def test_monthly_check(files, capsys):
    assert main(args(files, "check"), now=REVIEW_DAY) == 0
    out = capsys.readouterr().out
    assert out.startswith("# Monthly stock check, 2027-02-22")
    assert "**PFE**: fails the fundamentals screen" in out
    assert (next((files / "runs").iterdir()) / "report.md").exists()


def test_stock_runs_notify(files, monkeypatch):
    import etf_trade.notify as nt
    sent = []
    monkeypatch.setattr(nt, "notify", lambda title, body, cfg, **kw: sent.append((title, body, cfg)))
    (files / "settings.yaml").write_text(yaml.safe_dump({"notify": {"enabled": True}}))
    extra = ("--no-save", "--settings", str(files / "settings.yaml"))

    assert main(args(files, "check", *extra), now=REVIEW_DAY) == 0
    title, body, cfg = sent[-1]
    assert title == "Monthly stock check: 1 flag" and body.startswith("PFE: fails the fundamentals screen")
    assert cfg == {"enabled": True}

    assert main(args(files, "review", "--no-research", *extra), client=fake_client([]),
                now=REVIEW_DAY) == 0
    title, body, _ = sent[-1]
    assert title == "Stock review: 2 trades to consider"
    assert body.splitlines()[:2] == ["SELL PFE 3.0% -> 0.0%", "BUY MSFT 0.0% -> 5.0%"]
