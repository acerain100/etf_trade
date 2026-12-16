"""End-to-end run with the real Anthropic SDK and a fake HTTP server."""
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx2 as httpx
import yaml

import anthropic
from etf_trade.cli import main, pick_session

CT = ZoneInfo("America/Chicago")
MONDAY_PRE_OPEN = datetime(2026, 12, 14, 7, 45, tzinfo=CT)

ANSWER = {
    "market_view": "Growth and gold lead; long Treasuries are in a downtrend.",
    "picks": [
        {"ticker": "QQQ", "action": "buy", "target_weight": 0.2, "confidence": "high",
         "reason": "Top score with strong 6 and 12 month momentum."},
        {"ticker": "GLD", "action": "buy", "target_weight": 0.15, "confidence": "medium",
         "reason": "Positive momentum and low volatility."},
        {"ticker": "TLT", "action": "sell", "target_weight": 0.0, "confidence": "medium",
         "reason": "Below its 200-day average with negative momentum."},
        {"ticker": "SPY", "action": "buy", "target_weight": 0.3, "confidence": "low",
         "reason": "Over the limit on purpose, to test the risk check."},
    ],
    "cash_weight": 0.65,
    "risks": ["A sharp rate cut could reverse the bond trend."],
}


def fake_client(captured: list):
    def handler(request: httpx.Request) -> httpx.Response:
        captured.append({"url": str(request.url), "headers": dict(request.headers),
                         "body": json.loads(request.content)})
        return httpx.Response(200, json={
            "id": "msg_test", "type": "message", "role": "assistant",
            "model": "claude-opus-5-5", "stop_reason": "end_turn", "stop_sequence": None,
            "content": [{"type": "text", "text": json.dumps(ANSWER)}],
            "usage": {"input_tokens": 1000, "output_tokens": 300},
        })
    return anthropic.Anthropic(api_key="test",
                               http_client=httpx.Client(transport=httpx.MockTransport(handler)))


def write_settings(tmp_path: Path, prices) -> tuple[Path, Path]:
    settings = yaml.safe_load(open("config/settings.yaml"))
    settings["universe"] = {t: {"name": t, "group": "test"} for t in prices.columns}
    settings["runs_dir"] = str(tmp_path / "runs")
    settings["portfolio_file"] = str(tmp_path / "portfolio.yaml")
    (tmp_path / "portfolio.yaml").write_text(yaml.safe_dump({"holdings": {"TLT": 0.1}}))
    cfg = tmp_path / "settings.yaml"
    cfg.write_text(yaml.safe_dump(settings))
    csv = tmp_path / "prices.csv"
    prices.to_csv(csv)
    return cfg, csv


def test_full_run_with_claude(tmp_path, prices, capsys):
    cfg, csv = write_settings(tmp_path, prices)
    captured: list = []
    rc = main(["--config", str(cfg), "--prices-csv", str(csv),
               "--journal", str(tmp_path / "none.csv")], client=fake_client(captured),
              now=MONDAY_PRE_OPEN)
    assert rc == 0

    req = captured[0]
    assert req["url"].endswith("/v1/messages")
    body = req["body"]
    assert body["model"] == "claude-opus-5-5"
    assert body["thinking"] == {"type": "adaptive"}
    assert body["output_config"]["effort"] == "high"
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert body["fallbacks"] == "default"
    assert "server-side-fallback-2026-07-01" in req["headers"]["anthropic-beta"]
    assert '"TLT": 0.1' in body["messages"][0]["content"]
    assert body["messages"][0]["content"].startswith("Pre-open run.")

    report = capsys.readouterr().out
    assert "| SELL | TLT |" in report
    assert "| BUY | QQQ |" in report
    assert "SPY buy to 30.0%: target 30.0% is above the 20% position limit" in report

    run_dir = next((tmp_path / "runs").iterdir())
    assert run_dir.name == "2026-12-14_074500_pre_open"
    result = json.loads((run_dir / "result.json").read_text())
    assert [t["ticker"] for t in result["approved_trades"]] == ["TLT", "QQQ", "GLD"]
    assert (run_dir / "signals.csv").exists()
    assert "prompt" in json.loads((run_dir / "inputs.json").read_text())


def test_signals_only_run(tmp_path, prices, capsys):
    cfg, csv = write_settings(tmp_path, prices)
    assert main(["--config", str(cfg), "--prices-csv", str(csv), "--no-claude", "--no-save"],
                now=datetime(2026, 12, 14, 11, 30, tzinfo=CT)) == 0
    out = capsys.readouterr().out
    assert "Signals only" in out and "## Signal ranking" in out
    assert out.startswith("# Midday ETF recommendations, intraday prices of")


def test_evening_run_is_after_close_even_if_asked_for_midday(tmp_path, prices, capsys):
    cfg, csv = write_settings(tmp_path, prices)
    seven_pm = datetime(2026, 12, 15, 19, 0, tzinfo=CT)
    assert main(["--config", str(cfg), "--prices-csv", str(csv), "--no-claude", "--no-save",
                 "--session", "midday"], now=seven_pm) == 0
    captured = capsys.readouterr()
    assert captured.out.startswith("# After-close ETF recommendations, closing prices of")
    assert "so this run counts as after_close" in captured.err


def test_weekend_is_skipped(tmp_path, prices, capsys):
    cfg, csv = write_settings(tmp_path, prices)
    saturday = datetime(2026, 12, 19, 11, 30, tzinfo=CT)
    assert main(["--config", str(cfg), "--prices-csv", str(csv), "--no-claude"], now=saturday) == 0
    assert "market closed, skipping" in capsys.readouterr().out
    assert not (tmp_path / "runs").exists()


def test_pick_session_by_central_time():
    day = lambda h, m: datetime(2026, 12, 14, h, m, tzinfo=CT)
    assert pick_session(day(7, 45)) == "pre_open"
    assert pick_session(day(8, 30)) == "midday"
    assert pick_session(day(14, 59)) == "midday"
    assert pick_session(day(15, 0)) == "after_close"
    assert pick_session(day(19, 0)) == "after_close"


def test_midday_skips_when_no_prices_for_today(tmp_path, prices, capsys, monkeypatch):
    cfg, _ = write_settings(tmp_path, prices)
    monkeypatch.setattr("etf_trade.cli.fetch_prices", lambda tickers, period: prices)
    holiday_noon = datetime(2026, 12, 25, 11, 30, tzinfo=CT)  # prices end in 2026-02
    assert main(["--config", str(cfg), "--no-claude"], now=holiday_noon) == 0
    assert "Skipping this midday run" in capsys.readouterr().out
