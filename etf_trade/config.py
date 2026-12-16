"""Load settings and the current portfolio from YAML."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

DEFAULT_SETTINGS = Path("config/settings.yaml")


def load_settings(path: str | Path = DEFAULT_SETTINGS) -> dict[str, Any]:
    with open(path) as f:
        settings = yaml.safe_load(f)
    if not settings.get("universe"):
        raise ValueError(f"{path}: 'universe' must list at least one ticker")
    return settings


def load_portfolio(path: str | Path) -> dict[str, float]:
    """Return {ticker: weight}. A missing file means all cash."""
    p = Path(path)
    if not p.exists():
        return {}
    with open(p) as f:
        data = yaml.safe_load(f) or {}
    holdings = data.get("holdings") or {}
    out = {str(t).upper(): float(w) for t, w in holdings.items() if float(w) != 0}
    total = sum(out.values())
    if total > 1.0001:
        raise ValueError(f"{path}: holdings add up to {total:.2%}, more than 100%")
    return out
