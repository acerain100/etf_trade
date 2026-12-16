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
    "news_factors": ["Fed held rates on 2026-12-10 [1]"],
    "risks": ["A sharp rate cut could reverse the bond trend."],
}


RESEARCH_TURNS = [
    # First turn pauses mid-search; the client must resume it.
    {"stop_reason": "pause_turn", "content": [
        {"type": "server_tool_use", "id": "srvtoolu_1", "name": "web_search",
         "input": {"query": "Fed decision December 2026"}},
        {"type": "web_search_tool_result", "tool_use_id": "srvtoolu_1", "content": [
            {"type": "web_search_result", "url": "https://www.federalreserve.gov/x",
             "title": "FOMC statement", "encrypted_content": "abc", "page_age": "2026-12-10"}]},
    ]},
    {"stop_reason": "end_turn", "content": [
        {"type": "text", "text": "## Macro and policy\n- 2026-12-10: The Fed held rates.",
         "citations": [{"type": "web_search_result_location", "url": "https://www.federalreserve.gov/x",
                        "title": "FOMC statement", "cited_text": "held", "encrypted_index": "e"}]},
        {"type": "text", "text": "\n- Nothing else material."},
    ]},
]


def fake_client(captured: list, research_fails: bool = False):
    research_calls = iter(RESEARCH_TURNS)

    def reply(stop_reason, content, usage=None):
        return httpx.Response(200, json={
            "id": f"msg_{len(captured)}", "type": "message", "role": "assistant",
            "model": "claude-opus-5-5", "stop_reason": stop_reason, "stop_sequence": None,
            "content": content,
            "usage": usage or {"input_tokens": 1000, "output_tokens": 300},
        })

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        captured.append({"url": str(request.url), "headers": dict(request.headers), "body": body})
        if body.get("tools"):  # the web research call
            if research_fails:
                return httpx.Response(400, json={"type": "error", "error": {
                    "type": "invalid_request_error", "message": "boom"}})
            turn = next(research_calls)
            return reply(turn["stop_reason"], turn["content"], {
                "input_tokens": 20000, "output_tokens": 2000,
                "server_tool_use": {"web_search_requests": 1}})
        return reply("end_turn", [{"type": "text", "text": json.dumps(ANSWER)}])
    return anthropic.Anthropic(api_key="test", max_retries=0,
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

    assert len(captured) == 3  # research, research resumed, recommendation
    research_first, research_resume, req = captured
    assert research_first["body"]["tools"][0]["type"] == "web_search_20260318"
    assert research_resume["body"]["messages"][-1]["role"] == "assistant"
    assert "Federal Reserve" in research_first["body"]["messages"][0]["content"]
    assert req["url"].endswith("/v1/messages")
    body = req["body"]
    assert body["model"] == "claude-opus-5-5"
    assert body["thinking"] == {"type": "adaptive"}
    assert body["output_config"]["effort"] == "high"
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert body["fallbacks"] == "default"
    assert "server-side-fallback-2026-07-01" in req["headers"]["anthropic-beta"]
    assert '"TLT": 0.1' in body["messages"][0]["content"]
    prompt = body["messages"][0]["content"]
    assert prompt.startswith("Pre-open run.")
    assert "The Fed held rates. [1]" in prompt
    assert "[1] FOMC statement (https://www.federalreserve.gov/x)" in prompt

    report = capsys.readouterr().out
    assert "| SELL | TLT |" in report
    assert "| BUY | QQQ |" in report
    assert "SPY buy to 30.0%: target 30.0% is above the 20% position limit" in report
    assert "## News that shaped these picks" in report
    # research: 2 x (20k in $0.08, 2k out $0.04, 1 search $0.01); picks: 1k in, 300 out
    assert "Estimated API cost of this run: $0.27 (news research $0.26, picks $0.01)" in report
    assert "1. [FOMC statement](https://www.federalreserve.gov/x), 2026-12-10" in report

    run_dir = next((tmp_path / "runs").iterdir())
    assert run_dir.name == "2026-12-14_074500_pre_open"
    result = json.loads((run_dir / "result.json").read_text())
    assert [t["ticker"] for t in result["approved_trades"]] == ["TLT", "QQQ", "GLD"]
    assert (run_dir / "signals.csv").exists()
    research = json.loads((run_dir / "research.json").read_text())
    assert research["searches"] == ["Fed decision December 2026"]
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


def test_research_failure_does_not_stop_the_run(tmp_path, prices, capsys):
    cfg, csv = write_settings(tmp_path, prices)
    captured: list = []
    assert main(["--config", str(cfg), "--prices-csv", str(csv), "--no-save"],
                client=fake_client(captured, research_fails=True), now=MONDAY_PRE_OPEN) == 0
    out = capsys.readouterr()
    assert "news research failed" in out.err
    assert "No news research was run" in captured[-1]["body"]["messages"][0]["content"]
    assert "| BUY | QQQ |" in out.out


def test_no_research_flag_skips_search(tmp_path, prices):
    cfg, csv = write_settings(tmp_path, prices)
    captured: list = []
    assert main(["--config", str(cfg), "--prices-csv", str(csv), "--no-save", "--no-research"],
                client=fake_client(captured), now=MONDAY_PRE_OPEN) == 0
    assert len(captured) == 1 and not captured[0]["body"].get("tools")


def test_notifies_after_run_and_on_failure(tmp_path, prices, monkeypatch):
    import pytest
    import etf_trade.notify as nt
    sent = []
    monkeypatch.setattr(nt, "notify", lambda title, body, cfg, **kw: sent.append((title, body, cfg)))
    cfg, csv = write_settings(tmp_path, prices)
    settings = yaml.safe_load(cfg.read_text())
    settings["notify"] = {"enabled": True}
    cfg.write_text(yaml.safe_dump(settings))

    captured: list = []
    assert main(["--config", str(cfg), "--prices-csv", str(csv), "--no-save"],
                client=fake_client(captured), now=MONDAY_PRE_OPEN) == 0
    title, body, ncfg = sent[-1]
    assert title == "ETF pre-open: 3 trades to consider"
    assert body.splitlines()[0] == "SELL TLT 10% -> 0%" and "Cost $" in body
    assert ncfg == {"enabled": True}

    assert main(["--config", str(cfg), "--prices-csv", str(csv), "--no-save", "--no-notify"],
                client=fake_client(captured), now=MONDAY_PRE_OPEN) == 0
    assert len(sent) == 1

    with pytest.raises(FileNotFoundError):
        main(["--config", str(cfg), "--prices-csv", str(tmp_path / "missing.csv")],
             now=MONDAY_PRE_OPEN)
    assert sent[-1][0] == "ETF run failed"
