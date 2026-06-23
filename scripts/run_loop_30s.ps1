$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot\..
.\.venv\Scripts\python.exe .\main.py --loop --interval-seconds 30
