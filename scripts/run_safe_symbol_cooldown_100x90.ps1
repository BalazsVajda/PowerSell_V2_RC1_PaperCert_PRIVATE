Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $projectRoot

$branch = (git branch --show-current).Trim()
if ($branch -ne "codex/safe-runner-v1") {
    throw "WRONG_BRANCH: $branch"
}

$env:POWERSELL_DATA_DIR = "C:\PowerSellDataV2_AGGRESSIVE_SAFE_PYTEST"
$env:MAX_RISK_PER_TRADE_PCT = "1.3"
$env:DRY_RUN = "true"
$env:ENABLE_EXECUTION = "false"
$env:LIVE_TRADING_ENABLED = "false"
$env:QUICK_SCALP_ENABLED = "true"
$env:BREAKOUT_MOMENTUM_ENABLED = "true"
Remove-Item Env:POWERSELL_PORTFOLIO_SYMBOL_GOVERNOR -ErrorAction SilentlyContinue
$env:PYTHONUTF8 = "1"

& .\.venv\Scripts\python.exe -m pytest -q
$pytestExitCode = $LASTEXITCODE
if ($pytestExitCode -ne 0) {
    Write-Host "Az első pytest hibázott; egyszer újrapróbálom..." -ForegroundColor Yellow
    Start-Sleep -Seconds 2
    & .\.venv\Scripts\python.exe -m pytest -q
    $pytestExitCode = $LASTEXITCODE
}
if ($pytestExitCode -ne 0) {
    throw "PYTEST_FAILED_AFTER_RETRY"
}

$env:POWERSELL_DATA_DIR = "C:\PowerSellDataV2_AGGRESSIVE_SYMBOL_COOLDOWN_V1"

& .\.venv\Scripts\python.exe .\run_safe_symbol_cooldown.py `
    --cycles 100 `
    --interval-seconds 90 `
    --recovery-cycles 10 `
    --recovery-interval-seconds 90

exit $LASTEXITCODE
