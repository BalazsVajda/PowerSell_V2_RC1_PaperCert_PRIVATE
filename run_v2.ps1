$ErrorActionPreference = "Stop"

if ([string]::IsNullOrWhiteSpace($env:POWERSELL_DATA_DIR)) {
    $env:POWERSELL_DATA_DIR = "C:\PowerSellDataV2_LIVE_PUBLIC"
}

$PythonExe = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"

if (-not (Test-Path -LiteralPath $PythonExe)) {
    Write-Error "Missing Python runtime: .\.venv\Scripts\python.exe"
    exit 1
}

$VersionLine = & $PythonExe -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}')"
if (-not ($VersionLine -match '^3\.13\.')) {
    Write-Host "UNSUPPORTED_PYTHON_VERSION"
    Write-Host "Required: Python 3.13.x"
    Write-Host "Detected: Python $VersionLine"
    exit 1
}

& $PythonExe (Join-Path $PSScriptRoot "main.py") @args
exit $LASTEXITCODE
