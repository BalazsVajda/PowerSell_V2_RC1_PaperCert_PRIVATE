$ErrorActionPreference = "Stop"

$BotDir = $PSScriptRoot
$ProjectRoot = (Resolve-Path (Join-Path $BotDir "..\..")).Path
$PythonExe = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$BotMain = Join-Path $BotDir "main.py"

if (-not (Test-Path -LiteralPath $PythonExe)) {
    Write-Error "Missing Python runtime: $PythonExe"
    exit 1
}

$VersionLine = & $PythonExe -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}')"
if (-not ($VersionLine -match '^3\.13\.')) {
    Write-Host "UNSUPPORTED_PYTHON_VERSION"
    Write-Host "Required: Python 3.13.x"
    Write-Host "Detected: Python $VersionLine"
    exit 1
}

if ($args.Count -eq 0) {
    & $PythonExe $BotMain --mode paper --loop --interval-seconds 60
}
else {
    & $PythonExe $BotMain @args
}
exit $LASTEXITCODE
