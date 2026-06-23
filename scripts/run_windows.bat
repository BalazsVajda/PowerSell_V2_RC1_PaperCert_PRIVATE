@echo off
setlocal
py -m venv .venv
call .venv\Scripts\activate.bat
py -m pip install --upgrade pip
py -m pip install -r requirements.txt
if not exist .env copy .env.example .env
py main.py
endlocal
