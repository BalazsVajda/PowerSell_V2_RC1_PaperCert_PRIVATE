param(
    [string]$ProjectRoot = "C:\fö mappa\PowerSell_MASTER\00_AKTUALIS_RENDSZER\PowerSell_V2_RC1_PaperCert"
)
Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
$ExpectedBranch = "codex/dedicated-paper-bots-v1"
$ProjectRoot = (Resolve-Path -LiteralPath $ProjectRoot).Path
$PythonExe = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$Branch = (git -C $ProjectRoot branch --show-current).Trim()
if ($LASTEXITCODE -ne 0) { throw "GIT_BRANCH_READ_FAILED" }
if ($Branch -ne $ExpectedBranch) { throw "WRONG_BRANCH: expected=$ExpectedBranch actual=$Branch" }
$Bots = @(
    "pullback_ema25_spot_long", "pullback_ema25_spot_short",
    "pullback_ema25_futures_long", "pullback_ema25_futures_short",
    "quick_scalp_spot_long", "quick_scalp_spot_short",
    "quick_scalp_futures_long", "quick_scalp_futures_short",
    "breakout_momentum_spot_long", "breakout_momentum_spot_short",
    "breakout_momentum_futures_long", "breakout_momentum_futures_short"
)
Push-Location $ProjectRoot
try {
    foreach ($Bot in $Bots) {
        $BotMain = Join-Path $ProjectRoot "bots\$Bot\main.py"
        if (-not (Test-Path -LiteralPath $BotMain)) { throw "MISSING_BOT_MAIN: $BotMain" }
        Write-Host "SCAN-ONLY SMOKE: $Bot"
        & $PythonExe $BotMain --mode paper --scan-only --max-cycles 1
        if ($LASTEXITCODE -ne 0) { throw "BOT_SMOKE_FAILED: $Bot" }
        Write-Host "STATE VALIDATION: $Bot"
        & $PythonExe $BotMain --validate-paper-state
        if ($LASTEXITCODE -ne 0) { throw "BOT_STATE_INVALID: $Bot" }
    }
}
finally { Pop-Location }
Write-Host "ALL_12_BOTS_SCAN_ONLY_SMOKE_OK"
Write-Host "No paper order was allowed because --scan-only was used."
