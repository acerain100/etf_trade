#!/usr/bin/env bash
# Long-term stock run (macOS / Linux). Called by cron; see README.
# Usage: scripts/run_stocks.sh check     (monthly, code only)
#        scripts/run_stocks.sh review    (quarterly, calls Claude)
set -euo pipefail
cd "$(dirname "$0")/.."
COMMAND="${1:-check}"
if [ -f .venv/bin/activate ]; then source .venv/bin/activate; fi
mkdir -p logs
python -m etf_trade.stocks "$COMMAND" >> "logs/stocks.log" 2>&1
