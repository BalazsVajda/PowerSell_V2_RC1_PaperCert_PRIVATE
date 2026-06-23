# Gyors indítás Windows alatt

1. Csomag kibontása.
2. PowerShell megnyitása a mappában.
3. Parancsok:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
py -m pip install -r requirements.txt
copy .env.example .env
py main.py --offline --reset-paper
py main.py
```

## Folyamatos paper scanner

A rendszer csak lezárt gyertyákkal számol, ezért nincs alakuló gyertya/repaint alapú paper döntés.

Ajánlott 60 mp:

```powershell
.\.venv\Scripts\python.exe .\main.py --loop --interval-seconds 60
```

Gyors 30 mp:

```powershell
.\.venv\Scripts\python.exe .\main.py --loop --interval-seconds 30
```

Tiszta paper állapottal indulás:

```powershell
.\.venv\Scripts\python.exe .\main.py --loop --interval-seconds 60 --reset-paper
```

A `--reset-paper` loop módban csak az első ciklusban fut.

## Ha PowerShell tiltja a script futtatást

Használd a sima parancsokat egyenként, vagy futtasd:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\scripts\run_loop_60s.ps1
```

## Teszt

```powershell
py -m pip install -r requirements-dev.txt
py -m pytest -q
```

Zöld eredmény esetén a lokális alapfutás rendben van.
