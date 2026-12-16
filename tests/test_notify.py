import json
import subprocess

import pandas as pd
import pytest

from etf_trade import notify as nt
from etf_trade.risk import CheckedRecommendation, Trade


class FakeResp:
    status = 200
    def __enter__(self): return self
    def __exit__(self, *a): return False


@pytest.fixture
def sent(monkeypatch):
    calls = {"ntfy": [], "mac": []}
    def urlopen(req, timeout, context=None):
        calls["ntfy"].append((req.full_url, json.loads(req.data)))
        calls.setdefault("ctx", []).append(context)
        return FakeResp()
    def run(cmd, **kw):
        calls["mac"].append(cmd)
        return subprocess.CompletedProcess(cmd, 0, "", "")
    monkeypatch.setattr(nt.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(nt.subprocess, "run", run)
    monkeypatch.setattr(nt.shutil, "which", lambda name: "/usr/bin/osascript")
    monkeypatch.setattr(nt.sys, "platform", "darwin")
    monkeypatch.delenv(nt.TOPIC_ENV, raising=False)
    return calls


ON = {"enabled": True, "ntfy": {"topic": "etf-trade-secret123"}, "mac": {"enabled": True}}


def test_off_by_default_sends_nothing(sent):
    assert nt.notify("t", "m", {}) == {}
    assert sent["ntfy"] == [] and sent["mac"] == []


def test_sends_to_phone_and_mac(sent):
    res = nt.notify("ETF pre-open: 1 trade", 'BUY "QQQ" 0% -> 20%', ON, tags=["x"])
    assert res == {"ntfy": "sent", "mac": "sent"}
    url, body = sent["ntfy"][0]
    assert url == "https://ntfy.sh"
    assert body["topic"] == "etf-trade-secret123" and body["title"] == "ETF pre-open: 1 trade"
    import ssl
    ctx = sent["ctx"][0]
    assert isinstance(ctx, ssl.SSLContext) and ctx.verify_mode == ssl.CERT_REQUIRED
    assert len(ctx.get_ca_certs()) > 50  # certifi bundle loaded
    cmd = sent["mac"][0]
    assert cmd[0] == "osascript" and cmd[-2:] == ["ETF pre-open: 1 trade", 'BUY "QQQ" 0% -> 20%']


def test_env_var_topic_and_missing_topic(sent, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)  # no config/ntfy_topic here
    cfg = {"enabled": True, "ntfy": {}, "mac": {"enabled": False}}
    assert nt.notify("t", "m", cfg)["ntfy"].startswith("skipped: no topic")
    monkeypatch.setenv(nt.TOPIC_ENV, "from-env")
    assert nt.notify("t", "m", cfg) == {"ntfy": "sent"}
    assert sent["ntfy"][-1][1]["topic"] == "from-env"


def test_failures_never_raise(monkeypatch, capsys):
    def boom(*a, **k): raise OSError("network down")
    monkeypatch.setattr(nt.urllib.request, "urlopen", boom)
    monkeypatch.setattr(nt.sys, "platform", "linux")
    res = nt.notify("t", "m", ON)
    assert res["ntfy"] == "failed: network down"
    assert res["mac"] == "skipped: not a Mac"
    assert "ntfy notification failed" in capsys.readouterr().err


def test_setup_writes_private_topic(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "config").mkdir()
    monkeypatch.delenv(nt.TOPIC_ENV, raising=False)
    nt.main(["--setup"])
    topic = (tmp_path / "config/ntfy_topic").read_text().strip()
    assert topic.startswith("etf-trade-") and len(topic) >= 30


def test_etf_summary():
    checked = CheckedRecommendation(trades=[Trade("QQQ", "buy", 0.0, 0.2, "high", "r"),
                                            Trade("TLT", "sell", 0.1, 0.0, "medium", "r")],
                                    rejected=[{"ticker": "SPY"}])
    title, body = nt.etf_summary("midday", None, checked, {"total_usd": 0.34})
    assert title == "ETF midday: 2 trades to consider"
    assert body.splitlines() == ["BUY QQQ 0% -> 20%", "SELL TLT 10% -> 0%",
                                 "1 pick(s) rejected by risk checks", "Cost $0.34"]
    sig = pd.DataFrame(index=["XLV", "XLP", "XLE", "SHY", "VNQ", "IEF"])
    assert nt.etf_summary("after_close", sig) == ("ETF after-close: signals only",
                                                  "Top ranked: XLV, XLP, XLE, SHY, VNQ")


def test_stock_check_summary():
    assert nt.stock_check_summary({})[0] == "Monthly stock check: all clear"
    title, body = nt.stock_check_summary({"PFE": ["fails the screen", "no thesis"]})
    assert title == "Monthly stock check: 1 flag"
    assert body == "PFE: fails the screen (+1 more)"
