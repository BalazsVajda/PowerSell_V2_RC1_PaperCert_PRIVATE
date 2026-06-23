# PowerSell Fejlesztési Roadmap V1

**Projekt:** PowerSell / Befektetés  
**Cél:** a fejlesztési lépések sorrendjének rögzítése, hogy ne ugorjunk rossz irányba

---

## 1. Alapelv

A PowerSell fejlesztése nem kapkodva, hanem szintekre bontva történik.

Minden szint csak akkor léphet tovább, ha az előző:

- fut,
- logol,
- visszaellenőrizhető,
- dokumentált,
- nem sérti a risk szabályokat.

---

## 2. Jelenlegi célállapot

A jelenlegi cél nem az éles automata kereskedés.

A jelenlegi cél:

- futtatható scanner,
- paper/shadow napló,
- stabil kódbázis,
- tiszta mappastruktúra,
- dokumentált szabályrendszer,
- hiba esetén gyors javítási folyamat.

---

## 3. V1 - Alap scanner / dry-run

**Cél:** a rendszer induljon és setupokat/reject okokat adjon.

Funkciók:

- Binance public kline lekérés,
- spot és futures piac figyelés,
- EMA / RSI / MACD / ATR / Volume számítás,
- pullback logika,
- minimum RR ellenőrzés,
- reject okok kiírása.

Kész állapot feltétele:

- `py main.py` fut,
- nincs import hiba,
- ha nincs setup, érthetően írja: nincs jó belépő,
- ha van setup, 6 pontos formában adja.

🚀 **Azonnal hasznos fejlesztés:** pótolni kell minden hiányzó modult, amelyre a jelenlegi kód hivatkozik.

---

## 4. V1.1 - Futtathatósági javítás

**Cél:** a forrásmappa technikailag teljes legyen.

Ellenőrizendő fájlok:

```text
requirements.txt
.env.example
risk_manager.py
strategy_pullback.py
trade_logger.py
```

Kész állapot:

- nincs `ModuleNotFoundError`,
- nincs hiányzó dependency,
- futás végén van összefoglaló,
- hiba esetén logolható a kiváltó ok.

---

## 5. V1.2 - Logging alap

**Cél:** minden fontos futási esemény naplózása.

Naplózandó:

- indulási idő,
- beállítások,
- symbol lista,
- market típus,
- setup jelölt,
- reject ok,
- RR,
- entry/SL/TP,
- API hiba,
- futás vége.

Kész állapot:

```text
logs/scanner/YYYY-MM-DD_scanner_log.csv
```

vagy hasonló stabil logformátum.

---

## 6. V1.3 - Risk Manager audit

**Cél:** a pozícióméret, RR és napi limit számítása megbízható legyen.

Ellenőrzések:

- max napi loss,
- trade risk,
- leverage,
- SL távolság,
- notional méret,
- RR minimum.

Kész állapot:

- legalább alapteszt van,
- kézzel visszaszámolható,
- nem enged risk limit feletti setupot.

---

## 7. V1.4 - Shadow Logger finomítás

**Cél:** lazább setupok tanulási célú gyűjtése.

Fontos szabály:

A Shadow Logger nem ad éles belépőt.

Mérni kell:

- near-miss setupok száma,
- miért lettek elutasítva,
- utólag TP/SL szerint mi történt volna,
- milyen szabály lazítása lenne veszélyes.

🧪 **Tesztelést igénylő ötlet:** külön `strict` és `balanced` árnyéklogika A/B összehasonlítás.

---

## 8. V1.5 - Paper trade motor

**Cél:** éles pénz nélkül szimulált trade életciklus.

Kezelnie kell:

- entry,
- TP1,
- TP2,
- SL,
- BE,
- partial close,
- runner,
- PnL,
- napi összesítés.

Kész állapot:

- aktív és zárt pozíciók külön kezelve,
- egy gyertyán belül TP/SL esetén SL előbb,
- minden trade visszakereshető.

---

## 9. V2 - Command Center

**Cél:** egy átlátható központi futtató rendszer.

Funkciók:

- scanner indítás,
- paper állapot,
- shadow összesítés,
- napi PnL,
- reject report,
- aktív pozíció lista,
- hibaösszesítő.

Kész állapot:

- egy parancsból futtatható,
- érthető konzolkimenet,
- logok automatikus mentése.

---

## 10. V3 - Slack értesítő

**Cél:** a rendszer jelezzen, de ne döntsön.

Küldhet:

- nincs setup összefoglalót,
- setup jelöltet,
- reject riportot,
- napi stop figyelmeztetést,
- hibát.

Kész állapot:

- Slack csak értesít,
- nem nyit,
- nem zár,
- nem ír felül szabályt.

---

## 11. V4 - Anna Supervisor modul

**Cél:** automatikus vétó- és integritás-ellenőrzés.

Vétók:

```text
REJECTED_FOMO
REJECTED_LOW_RR
REJECTED_UNCLEAR_SETUP
REJECTED_RISK_LIMIT
REJECTED_MISSING_DATA
REJECTED_MARKET_NOISE
```

Kész állapot:

- minden setup kap supervisor státuszt,
- minden reject ok naplózva,
- hiányzó adatnál nincs végső trade válasz.

---

## 12. V5 - Backtest / statisztikai audit

**Cél:** múltbeli adatokon mérni a stratégiát.

Mérőszámok:

- winrate,
- átlag RR,
- max drawdown,
- profit factor,
- leggyakoribb reject ok,
- leggyakoribb vesztes setup típus.

Kész állapot:

- legalább 1-3 hónap historikus minta,
- nem csak egy nyerő példára építünk,
- stratégiamódosítás csak statisztika után.

---

## 13. V6 - Live micro test

⏳ **Későbbi szint**

Csak akkor jöhet, ha a paper stabil.

Feltétel:

- kis tőke,
- isolated futures,
- max 2x-5x,
- kötelező SL,
- napló és Binance állapot egyezés,
- kézi jóváhagyás.

---

## 14. V7 - Fél-automata működés

**Cél:** a rendszer előkészít, Balázs jóváhagy.

Működés:

- rendszer jelöl,
- risk számol,
- Slack jelez,
- Balázs dönt,
- execution csak engedéllyel.

---

## 15. V8 - Teljes operációs rendszer

**Hosszú távú cél:** stabil, auditált, több stratégiát és több tőkekeretet kezelő rendszer.

Csak akkor reális, ha:

- több hónap validáció van,
- visszateszt és paper eredmények egyeznek,
- hiba esetén automatikus stop működik,
- dokumentáció naprakész.

---

## 16. Következő konkrét lépés

🚀 **Azonnal hasznos fejlesztés**

A következő technikai lépés:

1. forrásmappa teljességének ellenőrzése,
2. hiányzó modulok pótlása,
3. `requirements.txt` és `.env.example` elkészítése,
4. `py main.py` futtatása,
5. teljes log visszaellenőrzése.

Ez fontosabb, mint új stratégiai funkció hozzáadása.
