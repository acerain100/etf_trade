"""Optional notifications after each run: phone push (ntfy) and Mac banners.

Off by default. Turn on under `notify:` in config/settings.yaml. A failed
notification only prints a warning; it never fails a run.

Set up the phone topic with:  python -m etf_trade.notify --setup
Send a test message with:     python -m etf_trade.notify --test
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import shutil
import ssl
import subprocess
import sys
import urllib.request
from pathlib import Path
from typing import Any

TOPIC_ENV = "ETF_TRADE_NTFY_TOPIC"
TOPIC_FILE = Path("config/ntfy_topic")  # git-ignored; written by --setup
SETTINGS_FILE = Path("config/settings.yaml")


def load_notify_config(path: str | Path = SETTINGS_FILE) -> dict[str, Any]:
    """The `notify:` section of settings.yaml, or {} if it can't be read."""
    try:
        import yaml
        return (yaml.safe_load(Path(path).read_text()) or {}).get("notify") or {}
    except Exception:
        return {}


def ntfy_topic(cfg: dict[str, Any]) -> str | None:
    """Topic from the env var, then settings, then the git-ignored topic file."""
    topic = os.environ.get(TOPIC_ENV) or (cfg.get("ntfy") or {}).get("topic")
    if not topic and TOPIC_FILE.exists():
        topic = TOPIC_FILE.read_text().strip()
    return topic or None


def notify(title: str, message: str, cfg: dict[str, Any] | None = None,
           tags: list[str] | None = None, priority: int = 3) -> dict[str, str]:
    """Send to every enabled channel. Returns {channel: "sent" | "skipped: ..." | "failed: ..."}."""
    cfg = load_notify_config() if cfg is None else cfg
    if not cfg.get("enabled", False):
        return {}
    results: dict[str, str] = {}
    ntfy_cfg = cfg.get("ntfy") or {}
    if ntfy_cfg.get("enabled", True):
        results["ntfy"] = _safe(lambda: _send_ntfy(title, message, ntfy_cfg, cfg, tags, priority))
    mac_cfg = cfg.get("mac") or {}
    if mac_cfg.get("enabled", True):
        results["mac"] = _safe(lambda: _send_mac(title, message))
    for channel, status in results.items():
        if status.startswith("failed"):
            print(f"warning: {channel} notification {status}", file=sys.stderr)
    return results


def _safe(fn) -> str:
    try:
        return fn()
    except Exception as e:  # notifications must never break a run
        return f"failed: {e}"


def _send_ntfy(title: str, message: str, ntfy_cfg: dict[str, Any], cfg: dict[str, Any],
               tags: list[str] | None, priority: int) -> str:
    topic = ntfy_topic(cfg)
    if not topic:
        return f"skipped: no topic (run python -m etf_trade.notify --setup or set {TOPIC_ENV})"
    server = str(ntfy_cfg.get("server", "https://ntfy.sh")).rstrip("/")
    # JSON publishing keeps non-ASCII titles intact (headers would not).
    body = {"topic": topic, "title": title, "message": message[:4000],
            "priority": priority, "tags": tags or []}
    req = urllib.request.Request(server, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    token = os.environ.get("ETF_TRADE_NTFY_TOKEN")  # only for a protected self-hosted server
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=10, context=_ssl_context()) as resp:
        if resp.status >= 300:
            return f"failed: HTTP {resp.status}"
    return "sent"


def _ssl_context() -> ssl.SSLContext:
    """Verify HTTPS with certifi's CA bundle when available.

    The python.org installer for macOS ships without system certificates, so the
    default context fails with CERTIFICATE_VERIFY_FAILED until the user runs
    "Install Certificates.command". certifi avoids that.
    """
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def _send_mac(title: str, message: str) -> str:
    if sys.platform != "darwin" or not shutil.which("osascript"):
        return "skipped: not a Mac"
    # Pass the text as arguments so quotes in it can't break the script.
    script = ["-e", "on run argv",
              "-e", "display notification (item 2 of argv) with title (item 1 of argv)",
              "-e", "end run"]
    proc = subprocess.run(["osascript", *script, title, message[:250]],
                          capture_output=True, text=True, timeout=10)
    if proc.returncode != 0:
        return f"failed: {proc.stderr.strip() or proc.returncode}"
    return "sent"


# --- Summaries -----------------------------------------------------------------

SESSION_LABEL = {"pre_open": "pre-open", "midday": "midday", "after_close": "after-close"}


def _money(cost: dict[str, float] | None) -> str:
    return f"Cost ${cost['total_usd']:.2f}" if cost else ""


def etf_summary(session: str, signals, checked=None, cost=None) -> tuple[str, str]:
    label = SESSION_LABEL.get(session, session)
    if checked is None:
        top = ", ".join(list(signals.index[:5]))
        return f"ETF {label}: signals only", f"Top ranked: {top}"
    lines = [f"{t.action.upper()} {t.ticker} {t.current_weight:.0%} -> {t.target_weight:.0%}"
             for t in checked.trades]
    n = len(checked.trades)
    title = f"ETF {label}: {n} trade{'s' if n != 1 else ''} to consider" if n else f"ETF {label}: no trades"
    if checked.rejected:
        lines.append(f"{len(checked.rejected)} pick(s) rejected by risk checks")
    if cost:
        lines.append(_money(cost))
    return title, "\n".join(lines) or "Hold current positions."


def stock_review_summary(checked=None, cost=None, flags=None) -> tuple[str, str]:
    if checked is None:
        n = len(flags or {})
        return "Stock review: ranking only", f"{n} holding(s) flagged by sell rules" if n else "No sell-rule flags"
    lines = [f"{t.action.upper()} {t.ticker} {t.current_weight:.1%} -> {t.target_weight:.1%}"
             for t in checked.trades]
    n = len(checked.trades)
    if checked.unaddressed_flags:
        lines.append(f"Flags not addressed: {', '.join(checked.unaddressed_flags)}")
    if cost:
        lines.append(_money(cost))
    title = f"Stock review: {n} trade{'s' if n != 1 else ''} to consider" if n else "Stock review: no trades"
    return title, "\n".join(lines) or "Hold current stocks."


def stock_check_summary(flags: dict[str, list[str]]) -> tuple[str, str]:
    if not flags:
        return "Monthly stock check: all clear", "No holdings tripped a sell rule."
    lines = [f"{t}: {why[0]}" + (f" (+{len(why) - 1} more)" if len(why) > 1 else "")
             for t, why in flags.items()]
    n = len(flags)
    return f"Monthly stock check: {n} flag{'s' if n != 1 else ''}", "\n".join(lines)


# --- Command line ----------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="etf_trade.notify", description=__doc__.split("\n")[0])
    ap.add_argument("--setup", action="store_true",
                    help=f"create a random ntfy topic and save it to {TOPIC_FILE}")
    ap.add_argument("--test", action="store_true", help="send a test notification")
    args = ap.parse_args(argv)
    cfg = load_notify_config()
    if args.setup:
        existing = ntfy_topic(cfg)
        if existing:
            print(f"A topic is already set: {existing}")
        else:
            topic = f"etf-trade-{secrets.token_urlsafe(18).replace('_', '').replace('-', '')[:24]}"
            TOPIC_FILE.write_text(topic + "\n")
            existing = topic
            print(f"Saved a new topic to {TOPIC_FILE}: {topic}")
        print("In the ntfy app tap +, enter this topic, and keep the server as ntfy.sh.")
        print("Anyone who knows the topic can read the messages, so keep it private.")
    if args.test:
        if not cfg.get("enabled"):
            print("Notifications are off. Set notify: enabled: true in config/settings.yaml.")
            return 1
        print(notify("ETF trade test", "Notifications are working.", cfg, tags=["white_check_mark"]))
    if not (args.setup or args.test):
        ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
