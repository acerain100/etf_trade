# Run one scheduled recommendation (Windows). Called by Task Scheduler; see README.
# Usage: powershell -ExecutionPolicy Bypass -File scripts\run_scheduled.ps1 -Session pre_open
param([ValidateSet("auto", "pre_open", "midday", "after_close")][string]$Session = "auto")
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")
$python = if (Test-Path ".venv\Scripts\python.exe") { ".venv\Scripts\python.exe" } else { "python" }
New-Item -ItemType Directory -Force -Path logs | Out-Null
& $python -m etf_trade --session $Session *>> "logs\scheduled.log"
