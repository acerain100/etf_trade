import numpy as np
import pandas as pd
import pytest


@pytest.fixture
def prices() -> pd.DataFrame:
    """300 business days of synthetic prices with clear winners and losers."""
    rng = np.random.default_rng(0)
    idx = pd.bdate_range("2025-01-01", periods=300)
    drifts = {"SPY": 0.0006, "QQQ": 0.0010, "TLT": -0.0004, "GLD": 0.0008, "XLE": 0.0}
    vols = {"SPY": 0.010, "QQQ": 0.014, "TLT": 0.009, "GLD": 0.008, "XLE": 0.020}
    data = {}
    for t, mu in drifts.items():
        rets = rng.normal(mu, vols[t], len(idx))
        data[t] = 100 * np.exp(np.cumsum(rets))
    return pd.DataFrame(data, index=idx)


@pytest.fixture
def signal_cfg() -> dict:
    return {
        "momentum_windows": {"mom_3m": 63, "mom_6m": 126, "mom_12m": 252},
        "skip_recent_days": 21,
        "trend_window": 200,
        "volatility_window": 63,
        "weights": {"mom_3m": 0.25, "mom_6m": 0.25, "mom_12m": 0.30,
                    "trend": 0.20, "volatility": -0.15},
    }


@pytest.fixture
def risk_cfg() -> dict:
    return {"max_position_weight": 0.20, "max_trades_per_week": 5,
            "min_cash_weight": 0.0, "min_weight_change": 0.02}
