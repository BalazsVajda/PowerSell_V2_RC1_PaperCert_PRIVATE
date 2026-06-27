param(
    [string]$ProjectRoot = "C:\fö mappa\PowerSell_MASTER\00_AKTUALIS_RENDSZER\PowerSell_V2_RC1_PaperCert",
    [int]$IntervalSeconds = 60
)
Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
if ($IntervalSeconds -lt 30) { throw "INTERVAL_TOO_LOW: minimum 30 seconds" }
$ExpectedBranch = "codex/dedicated-paper-bots-v1"
$ProjectRoot = (Resolve-Path -LiteralPath $ProjectRoot).Path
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
foreach ($Bot in $Bots) {
    $Runner = Join-Path $ProjectRoot "bots\$Bot\run.cmd"
    if (-not (Test-Path -LiteralPath $Runner)) { throw "MISSING_BOT_RUNNER: $Runner" }
}
Write-Host "Starting 12 independent PAPER processes."
Write-Host "EXECUTION=false | LIVE_BLOCKED=true"
foreach ($Bot in $Bots) {
    $Runner = Join-Path $ProjectRoot "bots\$Bot\run.cmd"
    Start-Process -FilePath "cmd.exe" -ArgumentList "/k", "`"$Runner`" --mode paper --loop --interval-seconds $IntervalSeconds" -WorkingDirectory $ProjectRoot
    Start-Sleep -Milliseconds 750
}
Write-Host "ALL_12_PAPER_BOTS_STARTED"
