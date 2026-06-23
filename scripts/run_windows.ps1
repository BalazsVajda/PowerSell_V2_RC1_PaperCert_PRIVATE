# PowerSell V1.4 PAPER 700 USDC - Windows indítás
Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

py -m venv .venv
.\.venv\Scripts\Activate.ps1
py -m pip install --upgrade pip
py -m pip install -r requirements.txt

if (!(Test-Path .env)) {
  Copy-Item .env.example .env
}

py main.py
