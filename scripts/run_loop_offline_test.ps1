$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot\..
.\.venv\Scripts\python.exe .\main.py --offline --loop --interval-seconds 30 --max-cycles 2 --reset-paper
