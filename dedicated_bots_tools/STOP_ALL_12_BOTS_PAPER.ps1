param(
    [string]$ProjectRoot = "C:\fö mappa\PowerSell_MASTER\00_AKTUALIS_RENDSZER\PowerSell_V2_RC1_PaperCert"
)
Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
$Targets = @(Get-CimInstance Win32_Process | Where-Object {
    $_.Name -match "python|powershell|pwsh|cmd" -and
    $_.CommandLine -and
    $_.CommandLine.Contains($ProjectRoot) -and
    $_.CommandLine.Contains("\\bots\\") -and
    $_.CommandLine -match "--loop"
})
if ($Targets.Count -eq 0) {
    Write-Host "NO_DEDICATED_BOT_LOOP_FOUND"
    exit 0
}
$Targets | Select-Object ProcessId, Name, CommandLine | Format-Table -AutoSize
foreach ($Target in $Targets) {
    Stop-Process -Id $Target.ProcessId -Force
}
Write-Host "DEDICATED_BOT_LOOPS_STOPPED"
