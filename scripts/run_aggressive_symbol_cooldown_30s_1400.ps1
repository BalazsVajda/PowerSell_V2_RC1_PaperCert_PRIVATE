Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $projectRoot

$branch = (git branch --show-current).Trim()
if ($branch -ne "codex/aggressive-symbol-cooldown-v1") {
    throw "WRONG_BRANCH: $branch"
}

$env:POWERSELL_DATA_DIR = "C:\PowerSellDataV2_AGGRESSIVE_SYMBOL_COOLDOWN_V1"
$env:MAX_RISK_PER_TRADE_PCT = "1.3"
$env:DRY_RUN = "true"
$env:ENABLE_EXECUTION = "false"
$env:LIVE_TRADING_ENABLED = "false"
$env:QUICK_SCALP_ENABLED = "true"
$env:BREAKOUT_MOMENTUM_ENABLED = "true"
$env:PYTHONUTF8 = "1"

& .\.venv\Scripts\python.exe -m pytest -q
if ($LASTEXITCODE -ne 0) {
    throw "PYTEST_FAILED"
}

& .\.venv\Scripts\python.exe .\run_aggressive_symbol_cooldown.py
exit $LASTEXITCODE
