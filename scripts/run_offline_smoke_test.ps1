# Hálózat nélküli ellenőrzés. API és internet nélkül is futnia kell.
Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

py -m venv .venv
.\.venv\Scripts\Activate.ps1
py -m pip install --upgrade pip
py -m pip install -r requirements-dev.txt

if (!(Test-Path .env)) {
  Copy-Item .env.example .env
}

py main.py --offline --reset-paper
py -m pytest -q
