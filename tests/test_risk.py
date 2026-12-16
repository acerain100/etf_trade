from etf_trade.recommend import Pick, Recommendation
from etf_trade.risk import check_recommendation

ALLOWED = {"SPY", "QQQ", "TLT", "GLD", "XLE"}


def rec(*picks, cash=0.5):
    return Recommendation(market_view="x", picks=[Pick(**p) for p in picks],
                          cash_weight=cash, news_factors=[], risks=[])


def p(ticker, action, w, conf="medium"):
    return dict(ticker=ticker, action=action, target_weight=w, confidence=conf, reason="r")


def test_valid_buys_pass(risk_cfg):
    out = check_recommendation(rec(p("SPY", "buy", 0.2), p("GLD", "buy", 0.15)),
                               {}, ALLOWED, risk_cfg, trades_left=5)
    assert [t.ticker for t in out.trades] == ["SPY", "GLD"]
    assert abs(out.cash_weight - 0.65) < 1e-9
    assert not out.rejected


def test_position_limit_and_universe_enforced(risk_cfg):
    out = check_recommendation(rec(p("SPY", "buy", 0.35), p("ARKK", "buy", 0.1)),
                               {}, ALLOWED, risk_cfg, trades_left=5)
    assert not out.trades
    whys = {r["ticker"]: r["why"] for r in out.rejected}
    assert "position limit" in whys["SPY"]
    assert "universe" in whys["ARKK"]


def test_weekly_trade_limit_keeps_sells_first(risk_cfg):
    holdings = {"TLT": 0.2}
    out = check_recommendation(
        rec(p("SPY", "buy", 0.2, "high"), p("TLT", "sell", 0.0, "low")),
        holdings, ALLOWED, risk_cfg, trades_left=1)
    assert [t.ticker for t in out.trades] == ["TLT"]
    assert out.rejected[0]["why"] == "weekly trade limit reached"
    assert out.target_weights == {}


def test_no_leverage_and_cash_floor(risk_cfg):
    holdings = {"SPY": 0.2, "QQQ": 0.2, "TLT": 0.2, "GLD": 0.2, "XLE": 0.15}
    out = check_recommendation(rec(p("XLE", "buy", 0.2)), holdings, ALLOWED,
                               risk_cfg, trades_left=5)
    assert [t.ticker for t in out.trades] == ["XLE"]  # exactly 100% invested is fine

    risk_cfg["min_cash_weight"] = 0.05
    out = check_recommendation(rec(p("XLE", "buy", 0.2)), holdings, ALLOWED,
                               risk_cfg, trades_left=5)
    assert not out.trades and "cash" in out.rejected[0]["why"]

    holdings["XLE"] = 0.2  # already over the cash floor; selling must still work
    out = check_recommendation(rec(p("XLE", "sell", 0.1)), holdings, ALLOWED,
                               risk_cfg, trades_left=5)
    assert [t.ticker for t in out.trades] == ["XLE"]


def test_small_changes_become_holds_and_contradictions_rejected(risk_cfg):
    out = check_recommendation(
        rec(p("SPY", "buy", 0.19), p("GLD", "sell", 0.1)),
        {"SPY": 0.18}, ALLOWED, risk_cfg, trades_left=5)
    assert out.trades == []
    assert out.holds[0]["ticker"] == "SPY"
    assert "contradicts" in out.rejected[0]["why"]
