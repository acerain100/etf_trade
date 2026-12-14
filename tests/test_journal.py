from datetime import date

from etf_trade.journal import trades_in_last_days


def test_counts_only_last_seven_days(tmp_path):
    p = tmp_path / "trades.csv"
    p.write_text("date,ticker,side,quantity,price,note\n"
                 "2026-12-01,SPY,buy,1,600,\n"
                 "2026-12-09,QQQ,buy,1,500,\n"
                 "2026-12-14,TLT,sell,2,90,\n")
    assert trades_in_last_days(p, 7, today=date(2026, 12, 14)) == 2
    assert trades_in_last_days(tmp_path / "missing.csv") == 0
