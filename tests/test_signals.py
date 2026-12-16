import numpy as np

from etf_trade.signals import compute_signals


def test_momentum_and_trend_match_hand_calculation(prices, signal_cfg):
    sig = compute_signals(prices, signal_cfg)
    s = prices["SPY"]
    assert np.isclose(sig.loc["SPY", "mom_3m"], s.iloc[-1] / s.iloc[-64] - 1)
    # 12-1 momentum: from 252 days back to 21 days back
    assert np.isclose(sig.loc["SPY", "mom_12m"], s.iloc[-22] / s.iloc[-253] - 1)
    assert np.isclose(sig.loc["SPY", "trend"], s.iloc[-1] / s.iloc[-200:].mean() - 1)


def test_ranking_orders_by_score(prices, signal_cfg):
    sig = compute_signals(prices, signal_cfg)
    assert list(sig["rank"]) == [1, 2, 3, 4, 5]
    assert sig["score"].is_monotonic_decreasing
    # The strongly falling fund should not rank first.
    assert sig.index[0] != "TLT"


def test_short_history_gives_nan_not_crash(prices, signal_cfg):
    sig = compute_signals(prices.iloc[-100:], signal_cfg)
    assert sig["mom_12m"].isna().all()
    assert sig["trend"].isna().all()
    assert sig["mom_3m"].notna().all()
