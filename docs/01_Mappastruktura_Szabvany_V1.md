# PowerSell Mappastruktúra Szabvány V1

**Projekt:** PowerSell / Befektetés  
**Cél:** átlátható, tiszta és később bővíthető forrásmappa kialakítása

---

## 1. Alapelv

A forrásmappában csak olyan fájl legyen, amelynek világos szerepe van.

Ne legyen bent:

- duplikált ZIP,
- régi beszélgetésrészlet,
- félkész válasz,
- kevert verzió,
- nem használt régi kód,
- teszt nélkül beemelt modul.

A cél nem az, hogy sok fájl legyen, hanem hogy minden fájlról tudjuk: miért van ott.

---

## 2. Ajánlott főmappa

```text
PowerSell/
│
├─ README.md
├─ .env.example
├─ .gitignore
├─ requirements.txt
│
├─ docs/
├─ src/
├─ tests/
├─ logs/
├─ journals/
├─ data/
├─ configs/
├─ reports/
└─ archive/
```

---

## 3. `docs/` mappa

Ide kerül minden szabály, kézikönyv és projektleírás.

```text
docs/
├─ 00_PowerSell_Projekt_Alkotmany_V1.md
├─ README_PowerSell_V1.md
├─ 01_Mappastruktura_Szabvany_V1.md
├─ 02_Agent_Struktura_V1.md
├─ 03_Fejlesztesi_Roadmap_V1.md
├─ 04_Futtatasi_Javitasi_Protokoll_V1.md
├─ PowerSell_Operacios_Kezikonyv_V1.pdf
├─ BALAZS_ANNA_SZABALYKONYV_V1.pdf
├─ Balazs_kereskedesi_tudasbazis.pdf
├─ Balazs_kereskedesi_tudasbazis.docx
├─ binance_grid_bot_tanulsagok_balazs.md
└─ grid_bot_elemzes_balazs.pdf
```

Szabály:

- Dokumentációs anyag nem keveredik a futtatható kóddal.
- Régi verzió mehet az `archive/` mappába.
- Forrásként csak tiszta, végleges anyag maradjon.

---

## 4. `src/` mappa

Ide kerül a futtatható rendszerkód.

```text
src/
├─ main.py
├─ config.py
├─ binance_public.py
├─ indicators.py
├─ models.py
├─ portfolio_manager.py
├─ risk_manager.py
├─ strategy_pullback.py
├─ trade_logger.py
├─ scanner_agent.py
├─ shadow_logger_agent.py
├─ journal_agent.py
├─ slack_agent.py
└─ supervisor.py
```

Jelenlegi fontos ellenőrzés:

⚠️ A mostani kód hivatkozik ezekre:

```text
risk_manager.py
strategy_pullback.py
trade_logger.py
```

Ha ezek nincsenek meg, a futás hibára fog menni.

---

## 5. `tests/` mappa

Ide kerülnek a tesztek.

```text
tests/
├─ test_indicators.py
├─ test_risk_manager.py
├─ test_strategy_pullback.py
├─ test_portfolio_manager.py
├─ test_trade_logger.py
└─ conftest.py
```

Szabály:

- Új modulhoz később tartozzon legalább alapteszt.
- Javítás után legalább egy releváns tesztet futtatni kell.

---

## 6. `logs/` mappa

Ide kerülnek a futási logok.

```text
logs/
├─ scanner/
├─ shadow/
├─ paper/
├─ errors/
└─ audit/
```

Kötelező logolni:

- futás ideje magyar idő szerint,
- symbol,
- market,
- irány,
- setup/reject ok,
- RR,
- SL/TP,
- API hiba,
- napi PnL,
- napi stop.

---

## 7. `journals/` mappa

Ide kerülnek a kereskedési naplók.

```text
journals/
├─ trade_journal.csv
├─ shadow_journal.csv
├─ paper_journal.csv
└─ weekly_review.md
```

A napló célja: később statisztika készüljön belőle.

---

## 8. `configs/` mappa

Ide kerülnek a beállítások.

```text
configs/
├─ symbols_core.json
├─ risk_config.json
├─ scanner_config.json
├─ shadow_config.json
└─ slack_config.example.json
```

Titkos kulcs nem kerülhet ide valódi értékkel.

---

## 9. `data/` mappa

Ide kerülhetnek letöltött vagy mentett piaci adatok.

```text
data/
├─ raw/
├─ processed/
└─ backtest/
```

Nagy adatfájlokat nem kell forrásként feltölteni, csak ha konkrét teszthez kell.

---

## 10. `reports/` mappa

Ide kerülnek a heti/havi kiértékelések.

```text
reports/
├─ weekly/
├─ monthly/
└─ audits/
```

Példa:

```text
reports/weekly/2026-06-16_weekly_review.md
```

---

## 11. `archive/` mappa

Ide kerül minden régi vagy bizonytalan anyag.

```text
archive/
├─ old_versions/
├─ old_conversations/
├─ deprecated_code/
└─ zip_backups/
```

Szabály:

- Ami archívumba került, az nem aktív forrás.
- Archív fájlból csak külön ellenőrzés után lehet visszaemelni bármit.

---

## 12. Tilos közvetlenül a főmappába dobálni

🚫 **Rossz irány kockázata**

Tilos a főmappát telepakolni:

- képernyőképekkel,
- régi zippekkel,
- más AI által generált félkész anyaggal,
- logokkal,
- egyszeri jegyzetekkel.

Minden fájlnak legyen helye.

---

## 13. Minimális futtatható csomag

A rendszer indulásához minimum ezek kellenek:

```text
README.md
requirements.txt
.env.example
main.py
config.py
binance_public.py
indicators.py
models.py
portfolio_manager.py
risk_manager.py
strategy_pullback.py
trade_logger.py
```

Ha ezekből egy hiányzik, előbb nem új funkciót építünk, hanem a futtathatóságot állítjuk helyre.

---

## 14. Záró szabály

A jó mappastruktúra nem dísz. Ez a projekt memóriája és védelme.

Ha rend van a mappában, gyorsabb a fejlesztés, kevesebb a hiba, és könnyebb visszaellenőrizni, mi változott.
