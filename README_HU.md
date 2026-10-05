# PowerSell V2 MULTI-STRATEGY ENGINE - PAPER ONLY - 700 USDC

Ez a csomag a Befektetés / PowerSell projekt futtatható paper verziója.

## Állapot

- Scanner: bekapcsolva
- Paper trade: bekapcsolva
- Folyamatos loop mód: bekapcsolható
- Javasolt loop: 60 mp
- Gyors loop: 30 mp
- Adatkezelés: csak lezárt gyertyák, nincs alakuló gyertya/repaint alapú döntés
- Biztonsági minimum: 30 mp
- Spot: bekapcsolva
- Futures paper: bekapcsolva
- Éles execution: kikapcsolva
- Binance API kulcs: nem kell
- Alaptőke: 700 USDC paper
- Napi stop: -3%, azaz -21 USDC
- Egy trade max risk: 1%, azaz max kb. 7 USDC
- Minimum RR: 1:2
- Futures max leverage szabály: 5x
- Alap futures paper leverage: 2x

## Mit csinál?

1. Publikus Binance gyertyákat kér le API kulcs nélkül.
2. 5m + 15m EMA pullback setupot keres.
3. Risk Manager ellenőrzi:
   - RR >= 2
   - SL jó oldalon van
   - TP sorrend jó
   - spot short tiltva
   - SL nem túl szoros / túl tág
   - pozícióméret nem lépi túl a szabályokat
4. Minden elfogadott és elutasított setupot naplóz.
5. Paper trade módban pending limit ordert rak le a paper state fájlba.
6. Következő futásoknál friss gyertyák alapján kezeli a pending / open paper pozíciókat.
7. Loop módban automatikusan ismétli a scannelést 60 vagy 30 másodpercenként.

## Python runtime baseline

PowerSell V2.0.4 production runtime:

- Python >=3.13,<3.14
- Javasolt: Python 3.13.14
- Python 3.14 nem támogatott ebben a projektben, mert Windows alatt intermittáló `0xC0000005` subprocess/import crash jelentkezett.
- A `main.py` standard-library-only verziókaput futtat a heavy runtime importok előtt.
- Nem támogatott verzió esetén kontrollált leállás:

```text
UNSUPPORTED_PYTHON_VERSION
Required: Python 3.13.x
```

Javasolt indítás:

```powershell
.\run_v2.ps1 --offline --loop --max-cycles 1
```

A `run_v2.ps1` kizárólag a projekt saját `.\.venv\Scripts\python.exe` runtime-ját használja, és előbb ellenőrzi a Python 3.13-at.

A `requirements-lock-py313.txt` a Python 3.13 baselinehoz rögzített dependency snapshot. Új lockot csak Python 3.13 virtualenvből szabad készíteni.


## Jev Shadow Supervisor V0.1

A TypeSafe/Jev integráció opcionális és alapból kikapcsolt, kizárólag shadow megfigyelő.

```text
JEV_SHADOW_ENABLED=false
TYPESAFE_API_KEY=<local secret>
JEV_SHADOW_MODEL=jev-latest
JEV_SHADOW_TIMEOUT_SEC=2.5
```

Bekapcsolva ciklusonként legfeljebb egy jelöltet értékel. A Jev eredménye nem módosítja a scanner, Risk Manager, RuleBasedSupervisor vagy paper broker döntését.

Kötelező invariantok:

```text
can_influence_trading=false
can_place_paper_order=false
can_live_execute=false
```

Log: `logs/jev_shadow/YYYY-MM-DD_jev_shadow.jsonl`

Részletes szabályok: `docs/JEV_SHADOW_V0_1.md`

## Windows indítás

PowerShellben a projekt mappájában:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
.\.venv\Scripts\python.exe -m pip install -r requirements-lock-py313.txt
copy .env.example .env
.\run_v2.ps1
```

## Folyamatos paper scanner

Javasolt, stabil mód:

```powershell
.\.venv\Scripts\python.exe .\main.py --loop --interval-seconds 60
```

Gyorsabb mód:

```powershell
.\.venv\Scripts\python.exe .\main.py --loop --interval-seconds 30
```

Első induláskor, ha tiszta paper állapot kell:

```powershell
.\.venv\Scripts\python.exe .\main.py --loop --interval-seconds 60 --reset-paper
```

Fontos: loop módban a `--reset-paper` csak az első ciklus előtt fut, nem törli percenként a paper állapotot.

Leállítás:

```text
Ctrl+C
```

## Scriptes indítás

```powershell
.\scripts\run_loop_60s.ps1
```

vagy:

```powershell
.\scripts\run_loop_30s.ps1
```

Ha PowerShell tiltja a script futtatást:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\scripts\run_loop_60s.ps1
```

## Offline próba

Internet nélkül:

```powershell
py main.py --offline --reset-paper
```

Loop offline teszt 2 ciklussal:

```powershell
.\scripts\run_loop_offline_test.ps1
```

Teljes smoke test:

```powershell
.\scripts\run_offline_smoke_test.ps1
```

## Teszt

```powershell
py -m pip install -r requirements-dev.txt
py -m pytest -q
```

## Fontos

Éles API kulcs most nem kell. Ez a csomag nem tartalmaz éles order-küldő modult.

Élesítés csak később jöhet, minimum ezek után:

1. több nap paper trade futás,
2. logok ellenőrzése,
3. Risk Manager audit,
4. paper eredmények statisztikája,
5. külön live checklist,
6. külön engedélyezett micro live teszt.

## Hol vannak a logok?

- `logs/scanner/YYYY-MM-DD_accepted.csv`
- `logs/scanner/YYYY-MM-DD_rejected.csv`
- `logs/paper/YYYY-MM-DD_paper_events.csv`
- `logs/errors/YYYY-MM-DD_errors.log`
- `logs/audit/YYYY-MM-DD_run_summary.jsonl`

## Paper state

A paper pozíciók itt vannak:

```text
data/paper_state.json
```

Újraindítás egyszeri módban:

```powershell
py main.py --reset-paper
```

Újraindítás loop módban:

```powershell
py main.py --loop --interval-seconds 60 --reset-paper
```

## Modulkapcsolók

A `.env` fájlban:

```text
ENABLE_SCANNER=true
ENABLE_PAPER_TRADE=true
ENABLE_SPOT=true
ENABLE_FUTURES=true
ENABLE_EXECUTION=false
DRY_RUN=true
LOOP_INTERVAL_SECONDS=60
```

`ENABLE_EXECUTION=false` marad. Ez szándékos biztonsági fal.
