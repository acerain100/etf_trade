#!/usr/bin/env bash
# Run one scheduled recommendation (macOS / Linux). Called by cron; see README.
# Usage: scripts/run_scheduled.sh [pre_open|midday]
set -euo pipefail
cd "$(dirname "$0")/.."
SESSION="${1:-auto}"
if [ -f .venv/bin/activate ]; then source .venv/bin/activate; fi
mkdir -p logs
python -m etf_trade --session "$SESSION" >> "logs/scheduled.log" 2>&1
