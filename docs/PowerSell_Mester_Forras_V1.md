# PowerSell Mester Forrás V1

**Projekt:** PowerSell / Befektetés  
**Készítve:** 2026-06-16 20:45 CEST  
**Cél:** a projektforrások számának csökkentése és a PowerSell dokumentáció + futtatási kód egyetlen, átlátható forrásfájlba rendezése.

---

## 0. Használati döntés Balázsnak

Ezt a fájlt tedd be projektforrásba:

- `PowerSell_Mester_Forras_V1.md`

Ez a fájl egyesíti:

- PowerSell Projekt Alkotmány V1
- README PowerSell V1
- Mappastruktúra Szabvány V1
- Agent Struktúra V1
- Fejlesztési Roadmap V1
- Futtatási és Javítási Protokoll V1
- Runtime Patch V1 leírás
- PowerSell futtatási fájlok tartalma kódrészletekben

---

## 1. Mit törölj a projektforrásból?

Töröld a forrásból ezeket:

- minden `*.pyc` fájl
- minden `__pycache__` mappa
- `powersell_runnable_v1.zip`
- `powersell_runtime_patch_v1.zip`
- `powersell_alapdokumentumok_v1.zip`
- a különálló dokumentációs fájlok, ha ez a mesterfájl már bent van:
  - `README_PowerSell_V1.md`
  - `00_PowerSell_Projekt_Alkotmany_V1.md`
  - `01_Mappastruktura_Szabvany_V1.md`
  - `02_Agent_Struktura_V1.md`
  - `03_Fejlesztesi_Roadmap_V1.md`
  - `04_Futtatasi_Javitasi_Protokoll_V1.md`
  - `README_RUNTIME_PATCH_V1.md`

Ne töröld a valódi `.py` forráskód fájlokat, ha futtatni is akarod a rendszert a gépeden.

---

## 2. Ajánlott projektforrás-lista 25 fájl alatt

A projektforrásba elég ezekből dolgozni:

1. `PowerSell_Mester_Forras_V1.md`
2. `PowerSell_Operacios_Kezikonyv_V1.pdf`
3. `BALAZS_ANNA_SZABALYKONYV_V1.pdf`
4. `Balazs_kereskedesi_tudasbazis.pdf`
5. `Balazs_kereskedesi_tudasbazis.docx`
6. `Balazs_trade_naplo_sablon.xlsx`
7. `grid_bot_elemzes_balazs.pdf`
8. `binance_grid_bot_tanulsagok_balazs.md`
9. `main.py`
10. `config.py`
11. `binance_public.py`
12. `indicators.py`
13. `models.py`
14. `portfolio_manager.py`
15. `risk_manager.py`
16. `strategy_pullback.py`
17. `trade_logger.py`
18. `requirements.txt`
19. `.env.example`

Ez 19 fájl. Van tartalékhely későbbi új moduloknak.

---

## 3. Tiltott forrásfájlok

Ne kerüljön projektforrásba:

- `.env`
- API kulcs
- Binance secret key
- valódi jelszó
- `*.pyc`
- `__pycache__`
- ZIP csomag, ha már ki van bontva
- duplikált régi verzió
- képernyőkép, ha csak ideiglenes ellenőrzés volt

---

## 4. Rövid futtatási parancs Windows PowerShellben

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
py -m pip install -r requirements.txt
copy .env.example .env
py main.py
```

**Biztonsági alap:** első körben `DRY_RUN=true`.

---

# A) Egyesített PowerSell dokumentáció



---

## Forrásdokumentum: `00_PowerSell_Projekt_Alkotmany_V1.md`


# PowerSell Projekt Alkotmány V1

**Projekt:** PowerSell / Befektetés  
**Státusz:** alapverzió, projektforrásba tehető  
**Cél:** a PowerSell teljes döntési, fejlesztési és dokumentációs rendjének legfelső szabálya

---

## 1. Alapelv

A PowerSell nem szerencsejáték, nem kapkodás és nem érzésalapú kereskedés.

A PowerSell célja egy stabil, tesztelt, naplózott, auditálható és fokozatosan fejleszthető kereskedési rendszer felépítése.

**Fő mondat:**  
Nem azt bizonyítjuk, hogy igazunk van. Azt keressük, hogy mi az igaz.

---

## 2. Döntési hierarchia

Ha két szabály vagy döntés ütközik, mindig a magasabb szint dönt.

1. **Tőkevédelem**
2. **Integritási szabályok**
3. **Anna Supervisor / audit / vétó**
4. **Risk management**
5. **Stratégiai setup szabályok**
6. **Indikátor jelek**
7. **Emberi megérzés / ötlet / hangulat**

Az érzés, izgalom, kapkodás vagy FOMO soha nem írhatja felül a tőkevédelmet.

---

## 3. Kötelező kereskedési alapelvek

- Nincs FOMO belépő.
- Nincs bosszútrade.
- Nincs vak belépő.
- Nincs élesítés validált paper/shadow eredmény nélkül.
- Nincs pozíció SL nélkül.
- Nincs belépő minimum 1:2 RR alatt.
- Nincs skálázás dokumentált eredmény nélkül.
- Ha nincs tiszta setup: **nincs belépő**.

---

## 4. Risk management alapszabály

A tőke védelme fontosabb, mint egyetlen nyerő trade.

Alapértékek:

- Napi max veszteség: **-3%**
- Egy trade max kockázat: **1%**
- Minimum RR: **1:2**
- Futures max leverage: **5x**
- Egy gyertyán belül TP és SL érintés esetén: **SL számít előbb**
- Bizonytalan piac: **nincs belépő**

---

## 5. Dokumentum-hierarchia

A PowerSell forrásban az alábbi dokumentumok tartoznak az alapréteghez:

1. `00_PowerSell_Projekt_Alkotmany_V1.md`
2. `README_PowerSell_V1.md`
3. `01_Mappastruktura_Szabvany_V1.md`
4. `02_Agent_Struktura_V1.md`
5. `03_Fejlesztesi_Roadmap_V1.md`
6. `04_Futtatasi_Javitasi_Protokoll_V1.md`
7. `PowerSell_Operacios_Kezikonyv_V1.pdf`
8. `BALAZS_ANNA_SZABALYKONYV_V1.pdf`

Ha ezek között ellentmondás van, az Alkotmány és az Integritási Szabály az erősebb.

---

## 6. Fejlesztési alapelv

A PowerSell fejlesztése iterációs rendszerben történik:

1. probléma vagy cél azonosítása
2. szabály vagy funkció megfogalmazása
3. kódmódosítás
4. tesztfuttatás
5. log visszaellenőrzés
6. javítás
7. dokumentálás
8. verzióváltás

**Kész állapot csak akkor van, ha van futás + log + visszaellenőrzés.**

---

## 7. Agent működési alapelv

Az agentek nem versenyeznek egymással. Minden agentnek külön feladata van.

- A Scanner jelöltet keres.
- A Shadow Logger adatot gyűjt.
- A Risk Manager tilt, ha limit sérül.
- A Journal Agent naplóz.
- A Slack Agent értesít.
- A Codex Agent kódot javít.
- Anna Supervisor ellenőriz, auditál, vétóz.

Az agentek nem nyithatnak éles kereskedést külön engedély és validáció nélkül.

---

## 8. Élesítés előtti feltételek

Éles vagy fél-automata működés csak akkor jöhet szóba, ha:

- a paper rendszer stabilan fut,
- nincs kritikus API hiba,
- a log és a Binance állapot egyezik,
- a napi stop működik,
- a pozícióméret-számítás auditált,
- az isolated futures beállítás ellenőrzött,
- a maximális leverage nem lépi túl az 5x értéket,
- a stratégia legalább több futási cikluson át értelmezhető eredményt ad.

---

## 9. Tiltott projektirányok

🚫 **Rossz irány kockázata**

Tilos a projektet úgy módosítani, hogy:

- gyorsabb nyitásokért gyengítjük a risk szabályokat,
- több jelért kivesszük a minimum RR-t,
- a Shadow Loggerből éles nyitólogikát csinálunk validáció nélkül,
- egyetlen nyerő példa alapján stratégiát skálázunk,
- hiányos log alapján döntünk,
- régi beszélgetésrészleteket tiszta forrásként kezelünk.

---

## 10. Záró szabály

A PowerSellben nem az a cél, hogy mindig legyen trade.

Az a cél, hogy amikor van trade, az tiszta, védhető, naplózott és visszaellenőrizhető legyen.

**Végső döntés:** mindig Balázsé.  
**Végső védelmi elv:** előbb rendszer, utána profit.


---

## Forrásdokumentum: `README_PowerSell_V1.md`


# PowerSell Command Center V1

**Projekt:** PowerSell / Befektetés  
**Típus:** Binance USDC alapú scanner + paper/shadow kereskedési rendszer  
**Állapot:** fejlesztés / paper / dry-run  
**Cél:** tiszta setupok keresése, naplózás, tesztelés és későbbi biztonságos automatizálás előkészítése

---

## 1. Rövid leírás

A PowerSell Command Center egy szabályalapú kereskedési projekt.

A rendszer célja:

- USDC párok figyelése,
- spot és futures setupok keresése,
- EMA / RSI / MACD / Volume / ATR alapú elemzés,
- pullback alapú belépők szűrése,
- minimum 1:2 RR ellenőrzés,
- paper/shadow naplózás,
- későbbi fél-automata vagy automata működés előkészítése.

A jelenlegi alapelv: **előbb stabil scanner, utána paper, utána csak validált live micro test.**

---

## 2. Biztonsági állapot

Ez a verzió alapértelmezetten **nem köt élesben**.

Kötelező:

- `DRY_RUN=true`
- nincs éles execution modul bekapcsolva
- nincs automatikus futures nyitás
- nincs API kulcsos kereskedés validáció nélkül

Ha a rendszerben `DRY_RUN=false`, akkor a futást meg kell állítani, amíg az élesítés nincs külön jóváhagyva.

---

## 3. Alap trading szabályok

- Nincs FOMO.
- Nincs bosszútrade.
- Nincs vak belépő.
- Nincs setup nélküli nyitás.
- Nincs RR 1:2 alatti trade.
- Nincs pozíció SL nélkül.
- Bizonytalan piacnál nincs belépő.
- A végső döntést mindig Balázs hozza meg.

---

## 4. Risk management

Alapértékek:

| Szabály | Érték |
|---|---:|
| Napi max veszteség | -3% |
| Egy trade max kockázat | 1% |
| Minimum RR | 1:2 |
| Futures max leverage | 5x |
| TP és SL egy gyertyán belül | SL számít előbb |

A risk szabály nem ajánlás, hanem védelmi fal.

---

## 5. Elsődleges párok

Alap induló lista:

- BTCUSDC
- ETHUSDC
- SOLUSDC
- BNBUSDC

Későbbi bővítés csak külön szabály és likviditási ellenőrzés után javasolt.

---

## 6. Indikátorok

A jelenlegi stratégiai készlet:

- EMA 7
- EMA 25
- EMA 50
- EMA 99
- EMA 200
- RSI 14
- MACD 12/26/9
- ATR 14
- Volume MA 20

Long trend alap:

```text
EMA7 > EMA25 > EMA99
```

Short trend alap:

```text
EMA7 < EMA25 < EMA99
```

---

## 7. Kötelező döntési sablon

Minden trade-elemzés kimenete:

1. Trend
2. Van-e belépő vagy nincs
3. Belépő zóna konkrét számokkal
4. TP célok
5. SL szint
6. Mi érvényteleníti a setupot

Ha ezek közül fontos adat hiányzik, nincs végső trade válasz.

---

## 8. Jelenlegi forrásfájlok

A forrásban jelenleg szereplő alapfájlok:

```text
README.md
binance_public.py
config.py
indicators.py
main.py
models.py
portfolio_manager.py
```

A dokumentációs források:

```text
PowerSell_Operacios_Kezikonyv_V1.pdf
BALAZS_ANNA_SZABALYKONYV_V1.pdf
Balazs_kereskedesi_tudasbazis.pdf
Balazs_kereskedesi_tudasbazis.docx
Balazs_trade_naplo_sablon.xlsx
binance_grid_bot_tanulsagok_balazs.md
grid_bot_elemzes_balazs.pdf
```

---

## 9. Fontos futtatási ellenőrzés

⚠️ **Lehetséges vakfolt**

A jelenlegi `main.py` és `portfolio_manager.py` olyan modulokra hivatkozik, amelyeknek a forrásmappában is meg kell lenniük:

```text
risk_manager.py
trade_logger.py
strategy_pullback.py
requirements.txt
.env.example
```

Ha ezek nincsenek a futtatási mappában, a program nem fog rendesen indulni.

Következő technikai javítási feladat:

1. ellenőrizni, hogy ezek a fájlok léteznek-e,
2. ha hiányoznak, pótolni,
3. futtatni:

```powershell
py main.py
```

4. a teljes hibalistát/logot visszaellenőrizni.

---

## 10. Windows PowerShell futtatási alap

Ajánlott futtatás:

```powershell
cd C:\Users\kuki9\Desktop\binance_python
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
py main.py
```

Ha a `requirements.txt` nincs meg, előbb pótolni kell.

---

## 11. Fejlesztési szabály

Minden javítás után kell:

1. futtatás,
2. teljes log mentés,
3. hiba vagy eredmény visszaküldése,
4. audit,
5. javítás,
6. verziófrissítés.

A „kész” állapot feltétele: **futtatás + log + visszaellenőrzés**.

---

## 12. Aktív verzióállapot

| Modul | Állapot |
|---|---|
| Scanner | fejlesztés / dry-run |
| Paper trade | előkészítés |
| Shadow Logger | tanulási adatgyűjtés |
| Slack | értesítő szint |
| Execution | tiltva |
| Supervisor | szabály/audit szint |

---

## 13. Záró szabály

A PowerSell nem belépőgyár. A PowerSell egy döntéstámogató és kockázatvédelmi rendszer.

Ha nincs jó belépő, akkor a jó döntés: **várás**.


---

## Forrásdokumentum: `01_Mappastruktura_Szabvany_V1.md`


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


---

## Forrásdokumentum: `02_Agent_Struktura_V1.md`


# PowerSell Agent Struktúra V1

**Projekt:** PowerSell / Befektetés  
**Cél:** az agentek szerepének, jogkörének és tiltásainak tiszta rögzítése

---

## 1. Alapelv

A PowerSell agent rendszerben minden agent külön szerepet kap.

Az agentek célja nem az, hogy több kockázatot vállaljanak, hanem hogy:

- elkülönítsék a feladatokat,
- csökkentsék a hibát,
- javítsák a naplózást,
- segítsék az auditot,
- megakadályozzák a rossz irányú fejlesztést.

Egy agent sem írhatja felül a risk szabályokat.

---

## 2. Döntési hierarchia agent szinten

1. Tőkevédelem
2. Anna Supervisor
3. Risk Manager
4. Strategy / Scanner Agent
5. Shadow Logger Agent
6. Journal Agent
7. Slack Agent
8. Codex Agent
9. Emberi ötlet / kísérlet

Ha bármely agent kockázati konfliktust lát, a nyitás tiltva van.

---

## 3. Anna Supervisor

**Feladat:** végső ellenőrzés, audit, vétó, projektirány védelme.

Jogköre:

- setup elutasítása,
- risk sérülés jelzése,
- hiányzó adat bekérése,
- FOMO tiltás,
- projektirány megállítása,
- dokumentációs hiány jelzése.

Vétó okok:

```text
REJECTED_FOMO
REJECTED_LOW_RR
REJECTED_UNCLEAR_SETUP
REJECTED_RISK_LIMIT
REJECTED_MISSING_DATA
REJECTED_MARKET_NOISE
REJECTED_NOT_VALIDATED
REJECTED_BAD_PROJECT_DIRECTION
```

Anna Supervisor nem azért van, hogy több trade legyen, hanem hogy ne legyen rossz trade.

---

## 4. Scanner Agent

**Feladat:** setup jelöltek keresése.

Figyeli:

- BTCUSDC
- ETHUSDC
- SOLUSDC
- BNBUSDC
- később bővíthető USDC párok

Elemzési alap:

- EMA 7/25/99/200
- RSI 14
- MACD
- ATR
- Volume MA
- pullback zóna
- RR minimum 1:2

Jogköre:

- jelöltet adhat,
- reject okot adhat,
- statisztikai adatot gyűjthet.

Tiltás:

- nem nyithat éles trade-et,
- nem írhatja felül a Risk Managert,
- nem fogadhat el RR 1:2 alatti setupot.

---

## 5. Shadow Logger Agent

**Feladat:** lazább setupok naplózása tanulási célra.

Fontos:

A Shadow Logger nem trade jelző, hanem adatgyűjtő.

Jogköre:

- near-miss jelöltek naplózása,
- lazább setupok eredményének mérése,
- statisztikai tanulság gyűjtése.

Tiltás:

- nem nyithat élesben,
- nem lehet közvetlen trade alap,
- nem cserélheti le a Scanner Agent szigorú logikáját.

⚠️ **Lehetséges vakfolt:** ha egy shadow setup nyerőnek tűnik, attól még nem lesz éles setup. Előbb külön validáció kell.

---

## 6. Risk Manager Agent

**Feladat:** tőkevédelmi döntések.

Figyeli:

- napi max veszteség,
- trade max kockázat,
- leverage,
- RR,
- SL távolság,
- pozícióméret,
- max aktív pozíció.

Jogköre:

- setup tiltása,
- pozícióméret csökkentése,
- kereskedés leállítása napi stop esetén.

Tiltás:

- nem engedhet risk limit feletti kötést,
- nem engedhet SL nélküli setupot,
- nem engedhet validáció nélküli leverage emelést.

---

## 7. Journal Agent

**Feladat:** naplózás és statisztika.

Naplózza:

- setup jelölt,
- reject ok,
- entry,
- SL,
- TP,
- RR,
- eredmény,
- PnL,
- napi összesítés,
- heti összesítés,
- hibák.

Jogköre:

- statisztikai jelentést készít,
- audit adatot ad,
- hiányzó logot jelez.

Tiltás:

- nem módosíthat stratégiát önállóan,
- nem nyithat trade-et.

---

## 8. Slack Agent

**Feladat:** értesítés.

Küldhet:

- setup jelöltet,
- reject összefoglalót,
- napi stop figyelmeztetést,
- API hiba értesítést,
- paper/shadow eredményt.

Tiltás:

- nem nyithat,
- nem zárhat,
- nem dönthet setup érvényességről.

Slack első körben csak értesítő.

---

## 9. Codex Agent

**Feladat:** kódjavítás, refaktor, tesztírás.

Dolgozhat:

- `.py` fájlokon,
- teszteken,
- README-n,
- dokumentáción,
- hibaüzenetek javításán.

Kötelező feltétel:

- csak konkrét feladatot kapjon,
- módosítás után legyen teszt vagy futtatási log,
- éles execution kódhoz külön jóváhagyás kell.

Tiltás:

- nem írhat éles kereskedési engedélyt külön kérés nélkül,
- nem törölhet risk védelmet,
- nem gyengítheti a Supervisor vétókat.

---

## 10. Execution Agent - későbbi szint

⏳ **Későbbi szint**

Az Execution Agent csak validált rendszer után jöhet.

Feladata később:

- limit order előkészítés,
- pozícióméret alkalmazása,
- SL/TP megbízások kezelése,
- Binance állapot ellenőrzés.

Élesítés előtti feltételek:

- paper stabil,
- shadow statisztika értelmezhető,
- risk manager auditált,
- Binance állapot és napló egyezik,
- isolated futures beállítás ellenőrzött,
- max 5x betartva.

---

## 11. Agent kommunikációs szabály

Minden agent kimenete legyen rövid és ellenőrizhető:

```text
időpont
agent neve
symbol
market
irány
állapot
ok
következő teendő
```

Példa:

```text
2026-06-16 20:30 CEST | Scanner Agent | BTCUSDC FUTURES LONG | REJECTED_LOW_RR | RR 1.45 < 2.00 | nincs belépő
```

---

## 12. Záró szabály

Az agent rendszer nem akkor jó, ha sok agent van.

Akkor jó, ha minden agent világosan tudja:

- mit csinálhat,
- mit nem csinálhat,
- mikor kell megállnia,
- mikor kell Anna Supervisorhoz fordulnia.


---

## Forrásdokumentum: `03_Fejlesztesi_Roadmap_V1.md`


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


---

## Forrásdokumentum: `04_Futtatasi_Javitasi_Protokoll_V1.md`


# PowerSell Futtatási és Javítási Protokoll V1

**Projekt:** PowerSell / Befektetés  
**Cél:** minden futtatás, hiba és javítás egységes kezelése

---

## 1. Alapelv

Nem találgatással javítunk.

A javítás sorrendje mindig:

1. futtatás,
2. teljes log,
3. hiba azonosítása,
4. ok meghatározása,
5. célzott javítás,
6. újrafuttatás,
7. visszaellenőrzés,
8. dokumentálás.

A tünet javítása kevés. Az okot kell megtalálni.

---

## 2. Futtatás előtti ellenőrzés

Minden futtatás előtt ellenőrizni kell:

- jó mappában vagyunk-e,
- virtuális környezet aktív-e,
- `requirements.txt` telepítve van-e,
- `.env` létezik-e,
- `DRY_RUN=true`,
- API kulcs nincs szükségtelenül bekapcsolva,
- minden importált modul megvan,
- internetkapcsolat rendben,
- Binance public endpoint elérhető.

---

## 3. Ajánlott Windows PowerShell parancsok

```powershell
cd C:\Users\kuki9\Desktop\binance_python
.\.venv\Scripts\Activate.ps1
py main.py
```

Első telepítésnél:

```powershell
cd C:\Users\kuki9\Desktop
mkdir binance_python
cd binance_python
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
py main.py
```

---

## 4. Kötelező bemásolandó log

Hiba esetén Balázs ne csak az utolsó sort küldje.

Kell:

```text
1. parancs, amit futtatott
2. teljes hibaüzenet elejétől végéig
3. utolsó 30-50 sor
4. futtatási mappa neve
5. milyen fájlokat módosított előtte
```

Jó minta:

```text
Parancs:
py main.py

Hiba:
[ide a teljes traceback]

Mappa:
C:\Users\kuki9\Desktop\binance_python

Előtte módosított fájl:
main.py
```

---

## 5. Hibatípusok és első reakció

| Hiba | Jelentés | Első teendő |
|---|---|---|
| `ModuleNotFoundError` | hiányzik egy `.py` modul vagy csomag | fájl/dependency pótlás |
| `ImportError` | rossz import vagy hiányzó név | import útvonal ellenőrzés |
| `NameError` | nem létező változó/függvény | elírás vagy hiányzó definíció |
| `KeyError` | hiányzó dataframe oszlop/adat | adatstruktúra ellenőrzés |
| `ValueError` | hibás érték/formátum | bemeneti adat ellenőrzés |
| Binance API error | endpoint/symbol/limit gond | public lekérés teszt |
| üres setup lista | lehet normális | reject okokat ellenőrizni |

---

## 6. Javítási szabály

Egy javítás egyszerre csak egy problémát célozzon.

Nem jó:

```text
átírunk 10 fájlt egyszerre, aztán nem tudjuk, mi rontotta el
```

Jó:

```text
1 hiba -> 1 javítás -> 1 futtatás -> 1 log -> 1 ellenőrzés
```

---

## 7. Verziózási szabály

Kisebb javítás:

```text
v1.1 -> v1.1.1
```

Új funkció:

```text
v1.1 -> v1.2
```

Nagyobb rendszerlépés:

```text
v1 -> v2
```

Minden verzióhoz kell:

- mi változott,
- miért változott,
- milyen hiba javult,
- milyen teszt futott,
- ismert korlát.

---

## 8. Tesztelési minimum

Minden javítás után legalább egy futtatás kell.

Minimum:

```powershell
py main.py
```

Ha vannak tesztek:

```powershell
pytest -q
```

Ha nincs pytest beállítva, előbb csak a futtatási logot használjuk.

---

## 9. Naplózási minimum

Minden futás végén legyen világos állapot:

```text
Futás ideje
DRY_RUN állapot
figyelt párok
talált setupok száma
reject okok
hibák
záró státusz
```

Ha a program csak hibával leáll, akkor a következő feladat a logolás javítása.

---

## 10. Trade döntésre vonatkozó protokoll

Ha a futás setupot ad, akkor is ellenőrizni kell:

1. trend tiszta-e,
2. belépő pullback-e vagy FOMO,
3. RR legalább 1:2-e,
4. SL logikus-e,
5. TP reális-e,
6. nincs-e fontos adat hiány,
7. nincs-e napi stop sérülés.

Ha bármelyik nem tiszta: nincs belépő.

---

## 11. Vészleállítás

Azonnali stop kell, ha:

- ismeretlen nyitás történik,
- log és Binance állapot nem egyezik,
- pozícióméret hibás,
- API hiba ismétlődik,
- napi veszteségstop sérül,
- a program nem magyarázható döntést hoz,
- `DRY_RUN=false` véletlenül aktív lesz.

Kétség esetén: **leállítás**.

---

## 12. Javítási jegyzőkönyv sablon

```text
Dátum:
Verzió:
Probléma:
Érintett fájl:
Hibaüzenet:
Javítás:
Futtatott parancs:
Eredmény:
Következő teendő:
```

---

## 13. Balázs munkafolyamata

Balázs feladata:

1. futtatja a kódot,
2. teljes logot bemásol,
3. jelzi, mit módosított,
4. nem csak az utolsó sort küldi,
5. megvárja az auditot,
6. utána megyünk tovább.

Ez a módszer már bizonyított: teljes logból sokkal pontosabban látni, mi a valódi hiba.

---

## 14. Anna / Supervisor munkafolyamata

Anna feladata:

1. log értelmezése,
2. hiba okának keresése,
3. rossz irány jelzése,
4. célzott javítás megadása,
5. ha kell, szabály-jelölt készítése,
6. következő futtatás pontos megadása.

---

## 15. Szabály-jelöltek kezelése

Új tanulság esetén kategorizálni kell:

- 🚫 Rossz irány kockázata
- ⚠️ Lehetséges vakfolt
- 🚀 Azonnal hasznos fejlesztés
- ⏳ Későbbi szint
- 🧪 Tesztelést igénylő ötlet

Példa:

```text
⚠️ Lehetséges vakfolt:
A Shadow Logger nyerő találatait nem szabad automatikusan éles setupként kezelni.
```

---

## 16. Záró szabály

A PowerSell javítási rendszere akkor jó, ha minden hiba után tisztábban látunk.

Nem gyorsan akarunk sokat változtatni. Pontosan akarunk jó irányba haladni.


---

## Forrásdokumentum: `README_RUNTIME_PATCH_V1.md`


# PowerSell Runtime Patch V1

Ez a csomag a PowerSell futtathatóságához szükséges hiányzó technikai fájlokat adja hozzá.

## Új fájlok

- `risk_manager.py`
- `strategy_pullback.py`
- `trade_logger.py`
- `requirements.txt`
- `.env.example`

## Frissített fájl

- `config.py`

A `config.py` alapértékei igazítva lettek a PowerSell V1 szabályokhoz:

- `ACCOUNT_EQUITY_USDC=400`
- `MAX_DAILY_LOSS_PCT=3`
- `MAX_RISK_PER_TRADE_PCT=1`
- `MAX_LEVERAGE=5`
- `MIN_RR=2`

## Telepítés Windows PowerShellben

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
py main.py
```

## Biztonság

A rendszer v1-ben továbbra is DRY_RUN / scanner rendszer. Nem nyit éles kötést.


---

# B) PowerSell futtatási kódok

Az alábbi rész a futtatható fájlok tartalmát tartalmazza ellenőrzéshez és forrásként.  
A gépen futtatáshoz ezeket külön fájlokként kell használni, ugyanilyen fájlnevekkel.



---

## Kódfájl: `requirements.txt`


```text
pandas>=2.2.0
requests>=2.31.0
python-dotenv>=1.0.0
```



---

## Kódfájl: `.env.example`


```dotenv
# PowerSell v1 alapbeállítások
# Biztonság: v1 csak DRY_RUN módban fusson.
DRY_RUN=true

# Piacok
ENABLE_SPOT=true
ENABLE_FUTURES=true

# Paper / scanner equity
ACCOUNT_EQUITY_USDC=400

# Kockázati szabályok
MAX_DAILY_LOSS_PCT=3
MAX_RISK_PER_TRADE_PCT=1
MAX_LEVERAGE=5
MIN_RR=2

# Elsődleges USDC párok
SYMBOLS=BTCUSDC,ETHUSDC,SOLUSDC,BNBUSDC
```



---

## Kódfájl: `config.py`


```python
from dataclasses import dataclass
import os
from dotenv import load_dotenv

load_dotenv()


def _bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name, str(default)).strip().lower()
    return raw in ("1", "true", "yes", "y", "on")


def _float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except ValueError:
        return default


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def _symbols() -> list[str]:
    raw = os.getenv("SYMBOLS", "BTCUSDC,ETHUSDC,SOLUSDC,BNBUSDC")
    return [s.strip().upper() for s in raw.split(",") if s.strip()]


@dataclass(frozen=True)
class Settings:
    dry_run: bool = _bool("DRY_RUN", True)
    enable_spot: bool = _bool("ENABLE_SPOT", True)
    enable_futures: bool = _bool("ENABLE_FUTURES", True)

    # PowerSell V1 paper alap: 400 USDC, napi max -3%, trade risk 1%, min RR 1:2.
    account_equity_usdc: float = _float("ACCOUNT_EQUITY_USDC", 400.0)
    max_daily_loss_pct: float = _float("MAX_DAILY_LOSS_PCT", 3.0)
    max_risk_per_trade_pct: float = _float("MAX_RISK_PER_TRADE_PCT", 1.0)
    max_leverage: int = _int("MAX_LEVERAGE", 5)
    min_rr: float = _float("MIN_RR", 2.0)

    symbols: tuple[str, ...] = tuple(_symbols())

    spot_base_url: str = os.getenv("SPOT_BASE_URL", "https://api.binance.com")
    futures_base_url: str = os.getenv("FUTURES_BASE_URL", "https://fapi.binance.com")


SETTINGS = Settings()
```



---

## Kódfájl: `models.py`


```python
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

Direction = Literal["LONG", "SHORT"]
Market = Literal["SPOT", "FUTURES"]

@dataclass(frozen=True)
class TradeSetup:
    symbol: str
    market: Market
    direction: Direction
    trend: str
    entry_low: float
    entry_high: float
    tp1: float
    tp2: float
    sl: float
    rr: float
    reason: str
    invalidation: str

@dataclass(frozen=True)
class RejectedSetup:
    symbol: str
    market: Market
    reason: str
```



---

## Kódfájl: `binance_public.py`


```python
from __future__ import annotations

import time
from typing import Literal
import requests
import pandas as pd

MarketType = Literal["spot", "futures"]

class BinancePublicClient:
    """Publikus Binance adatok. API kulcs NEM kell hozzá."""

    def __init__(self, spot_base_url: str, futures_base_url: str, timeout: int = 10):
        self.spot_base_url = spot_base_url.rstrip("/")
        self.futures_base_url = futures_base_url.rstrip("/")
        self.timeout = timeout

    def _get(self, url: str, params: dict) -> list:
        last_error = None
        for attempt in range(3):
            try:
                r = requests.get(url, params=params, timeout=self.timeout)
                r.raise_for_status()
                return r.json()
            except Exception as exc:
                last_error = exc
                time.sleep(0.4 * (attempt + 1))
        raise RuntimeError(f"Binance lekérés sikertelen: {last_error}")

    def klines(
        self,
        symbol: str,
        interval: str,
        market: MarketType = "spot",
        limit: int = 300,
    ) -> pd.DataFrame:
        if market == "spot":
            url = f"{self.spot_base_url}/api/v3/klines"
        elif market == "futures":
            url = f"{self.futures_base_url}/fapi/v1/klines"
        else:
            raise ValueError("market csak 'spot' vagy 'futures' lehet")

        raw = self._get(url, {"symbol": symbol.upper(), "interval": interval, "limit": limit})

        cols = [
            "open_time", "open", "high", "low", "close", "volume",
            "close_time", "quote_asset_volume", "number_of_trades",
            "taker_buy_base_volume", "taker_buy_quote_volume", "ignore"
        ]
        df = pd.DataFrame(raw, columns=cols)

        numeric = ["open", "high", "low", "close", "volume", "quote_asset_volume"]
        for c in numeric:
            df[c] = pd.to_numeric(df[c], errors="coerce")

        df["open_time"] = pd.to_datetime(df["open_time"], unit="ms", utc=True)
        df["close_time"] = pd.to_datetime(df["close_time"], unit="ms", utc=True)
        return df.dropna().reset_index(drop=True)
```



---

## Kódfájl: `indicators.py`


```python
from __future__ import annotations

import pandas as pd

def ema(series: pd.Series, length: int) -> pd.Series:
    return series.ewm(span=length, adjust=False).mean()

def rsi(close: pd.Series, length: int = 14) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)

    avg_gain = gain.rolling(length).mean()
    avg_loss = loss.rolling(length).mean()

    rs = avg_gain / avg_loss.replace(0, 1e-12)
    return 100 - (100 / (1 + rs))

def atr(df: pd.DataFrame, length: int = 14) -> pd.Series:
    high = df["high"]
    low = df["low"]
    close = df["close"]

    prev_close = close.shift(1)
    tr = pd.concat(
        [
            high - low,
            (high - prev_close).abs(),
            (low - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)

    return tr.rolling(length).mean()

def macd(close: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9):
    fast_ema = ema(close, fast)
    slow_ema = ema(close, slow)
    macd_line = fast_ema - slow_ema
    signal_line = ema(macd_line, signal)
    hist = macd_line - signal_line
    return macd_line, signal_line, hist

def add_indicators(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()

    for length in (7, 25, 50, 99, 200):
        out[f"ema_{length}"] = ema(out["close"], length)

    out["rsi_14"] = rsi(out["close"], 14)
    out["atr_14"] = atr(out, 14)
    out["macd"], out["macd_signal"], out["macd_hist"] = macd(out["close"])
    out["volume_ma_20"] = out["volume"].rolling(20).mean()

    return out.dropna().reset_index(drop=True)
```



---

## Kódfájl: `risk_manager.py`


```python
from __future__ import annotations

from dataclasses import dataclass
from typing import Tuple

from models import TradeSetup


@dataclass(frozen=True)
class RiskManager:
    """PowerSell v1 kockázatkezelő.

    Ez a modul csak számol és validál. Nem nyit éles kötést.
    Fő szabályok:
    - napi max loss limit
    - trade max risk limit
    - minimum RR
    - spotnál nincs tőkeáttétel
    - futuresnél max leverage limit
    """

    account_equity_usdc: float
    max_daily_loss_pct: float
    max_risk_per_trade_pct: float
    max_leverage: int
    min_rr: float

    def __post_init__(self) -> None:
        if self.account_equity_usdc <= 0:
            raise ValueError("account_equity_usdc pozitív szám kell legyen")
        if self.max_daily_loss_pct <= 0:
            raise ValueError("max_daily_loss_pct pozitív szám kell legyen")
        if self.max_risk_per_trade_pct <= 0:
            raise ValueError("max_risk_per_trade_pct pozitív szám kell legyen")
        if self.max_leverage < 1:
            raise ValueError("max_leverage minimum 1")
        if self.min_rr <= 0:
            raise ValueError("min_rr pozitív szám kell legyen")

    @property
    def daily_loss_limit_usdc(self) -> float:
        return self.account_equity_usdc * (self.max_daily_loss_pct / 100.0)

    @property
    def trade_risk_limit_usdc(self) -> float:
        return self.account_equity_usdc * (self.max_risk_per_trade_pct / 100.0)

    def validate_daily_loss(self, realized_daily_pnl_usdc: float) -> Tuple[bool, str]:
        """Napi veszteségkeret ellenőrzése.

        realized_daily_pnl_usdc negatív szám, ha veszteség van.
        """
        if realized_daily_pnl_usdc <= -self.daily_loss_limit_usdc:
            return False, (
                f"NAPI_STOP: realized_daily_pnl={realized_daily_pnl_usdc:.2f} USDC, "
                f"limit=-{self.daily_loss_limit_usdc:.2f} USDC"
            )
        return True, "OK"

    def validate_setup(self, setup: TradeSetup) -> Tuple[bool, str]:
        """Setup validálása a PowerSell alap kockázati szabályai szerint."""
        if setup.rr < self.min_rr:
            return False, f"RR_LOW: {setup.rr:.2f} < minimum {self.min_rr:.2f}"

        if setup.entry_low <= 0 or setup.entry_high <= 0 or setup.sl <= 0:
            return False, "PRICE_INVALID: entry/SL nem lehet nulla vagy negatív"

        if setup.entry_low > setup.entry_high:
            return False, "ENTRY_INVALID: entry_low nagyobb mint entry_high"

        entry_mid = self._entry_mid(setup)
        risk_per_unit = self._risk_per_unit(setup, entry_mid)
        if risk_per_unit <= 0:
            return False, "SL_INVALID: SL rossz oldalon van az entryhez képest"

        if setup.direction == "LONG":
            if setup.tp1 <= entry_mid or setup.tp2 <= setup.tp1:
                return False, "TP_INVALID: LONG TP célok rossz oldalon vagy rossz sorrendben vannak"
        elif setup.direction == "SHORT":
            if setup.tp1 >= entry_mid or setup.tp2 >= setup.tp1:
                return False, "TP_INVALID: SHORT TP célok rossz oldalon vagy rossz sorrendben vannak"
        else:
            return False, f"DIRECTION_INVALID: {setup.direction}"

        return True, "OK"

    def suggested_position_size(self, setup: TradeSetup) -> dict[str, float]:
        """Pozícióméret becslés a megengedett risk alapján.

        Visszatérés:
        - qty: becsült coin mennyiség
        - notional: pozíció névleges értéke USDC-ben
        - risk_usdc: becsült veszteség SL találatnál
        - entry_mid: entry zóna közepe
        """
        entry_mid = self._entry_mid(setup)
        risk_per_unit = self._risk_per_unit(setup, entry_mid)

        if risk_per_unit <= 0:
            return {
                "qty": 0.0,
                "notional": 0.0,
                "risk_usdc": 0.0,
                "entry_mid": round(entry_mid, 8),
            }

        max_risk_usdc = self.trade_risk_limit_usdc
        qty_by_risk = max_risk_usdc / risk_per_unit
        notional_by_risk = qty_by_risk * entry_mid

        max_notional = self.account_equity_usdc
        if setup.market == "FUTURES":
            max_notional = self.account_equity_usdc * self.max_leverage

        if notional_by_risk > max_notional:
            qty = max_notional / entry_mid
            notional = max_notional
            risk_usdc = qty * risk_per_unit
        else:
            qty = qty_by_risk
            notional = notional_by_risk
            risk_usdc = max_risk_usdc

        return {
            "qty": round(qty, 8),
            "notional": round(notional, 2),
            "risk_usdc": round(risk_usdc, 2),
            "entry_mid": round(entry_mid, 8),
        }

    @staticmethod
    def _entry_mid(setup: TradeSetup) -> float:
        return (setup.entry_low + setup.entry_high) / 2.0

    @staticmethod
    def _risk_per_unit(setup: TradeSetup, entry_mid: float) -> float:
        if setup.direction == "LONG":
            return entry_mid - setup.sl
        if setup.direction == "SHORT":
            return setup.sl - entry_mid
        return 0.0
```



---

## Kódfájl: `strategy_pullback.py`


```python
from __future__ import annotations

import pandas as pd

from models import RejectedSetup, TradeSetup


def _round_price(value: float) -> float:
    if value >= 1000:
        return round(value, 2)
    if value >= 100:
        return round(value, 3)
    if value >= 1:
        return round(value, 4)
    return round(value, 6)


def _last(df: pd.DataFrame) -> pd.Series:
    if df is None or df.empty:
        raise ValueError("Üres adatkeret")
    return df.iloc[-1]


def _recent_swing_low(df: pd.DataFrame, lookback: int = 20) -> float:
    return float(df.tail(lookback)["low"].min())


def _recent_swing_high(df: pd.DataFrame, lookback: int = 20) -> float:
    return float(df.tail(lookback)["high"].max())


def _volume_ok(row: pd.Series, min_ratio: float = 0.75) -> bool:
    volume_ma = float(row.get("volume_ma_20", 0) or 0)
    volume = float(row.get("volume", 0) or 0)
    if volume_ma <= 0:
        return False
    return volume >= volume_ma * min_ratio


def _long_trend_ok(row5: pd.Series, row15: pd.Series) -> bool:
    return (
        row15["ema_7"] > row15["ema_25"] > row15["ema_99"]
        and row5["ema_7"] > row5["ema_25"] > row5["ema_99"]
        and row5["close"] > row5["ema_99"]
    )


def _short_trend_ok(row5: pd.Series, row15: pd.Series) -> bool:
    return (
        row15["ema_7"] < row15["ema_25"] < row15["ema_99"]
        and row5["ema_7"] < row5["ema_25"] < row5["ema_99"]
        and row5["close"] < row5["ema_99"]
    )


def long_pullback_setup(symbol: str, market: str, df5: pd.DataFrame, df15: pd.DataFrame):
    """Biztonságosabb LONG pullback setup keresése.

    Nem FOMO belépőt ad. A belépő zóna az EMA25 körüli visszahúzás.
    Ha az ár túl messze van a zónától, elutasítja a setupot.
    """
    try:
        row5 = _last(df5)
        row15 = _last(df15)
    except Exception as exc:
        return RejectedSetup(symbol, market, f"ADAT_HIBA: {exc}")

    close = float(row5["close"])
    ema25 = float(row5["ema_25"])
    atr14 = float(row5["atr_14"])
    rsi14 = float(row5["rsi_14"])
    macd_hist = float(row5["macd_hist"])

    if atr14 <= 0:
        return RejectedSetup(symbol, market, "ATR_HIBA: ATR nem pozitív")

    if not _long_trend_ok(row5, row15):
        return RejectedSetup(symbol, market, "LONG_TREND_NEM_OK: 5m és 15m EMA trend nem egyezik")

    if not (42 <= rsi14 <= 66):
        return RejectedSetup(symbol, market, f"LONG_RSI_NEM_OK: RSI={rsi14:.2f}, elvárt 42-66")

    if macd_hist < 0:
        return RejectedSetup(symbol, market, f"LONG_MACD_NEM_OK: MACD histogram negatív {macd_hist:.6f}")

    if not _volume_ok(row5):
        return RejectedSetup(symbol, market, "LONG_VOLUME_GYENGE: volume < 0.75 * volume_ma_20")

    entry_low = ema25 - 0.35 * atr14
    entry_high = ema25 + 0.20 * atr14

    # FOMO-védelem: ha az ár már túl messze van a pullback zónától, nincs belépő.
    if close > entry_high + 0.80 * atr14:
        return RejectedSetup(symbol, market, "LONG_FOMO_VESZELY: ár túl messze van az EMA25 pullback zónától")

    swing_low = _recent_swing_low(df5, 20)
    sl = min(swing_low, entry_low - 0.90 * atr14)
    entry_mid = (entry_low + entry_high) / 2.0
    risk = entry_mid - sl

    if risk <= 0:
        return RejectedSetup(symbol, market, "LONG_SL_HIBA: SL nem az entry alatt van")

    tp1 = entry_mid + risk
    tp2 = entry_mid + 2.0 * risk
    rr = (tp2 - entry_mid) / risk

    return TradeSetup(
        symbol=symbol,
        market=market,  # type: ignore[arg-type]
        direction="LONG",
        trend="Emelkedő trend: 5m és 15m EMA7 > EMA25 > EMA99",
        entry_low=_round_price(entry_low),
        entry_high=_round_price(entry_high),
        tp1=_round_price(tp1),
        tp2=_round_price(tp2),
        sl=_round_price(sl),
        rr=round(rr, 2),
        reason=(
            "Pullback LONG: trend egyezik, RSI kontrollált, MACD pozitív, "
            "belépő csak EMA25 körüli zónában."
        ),
        invalidation="5m zárás EMA99 alatt vagy 15m trend törése; SL érintése után setup érvénytelen.",
    )


def short_pullback_setup(symbol: str, market: str, df5: pd.DataFrame, df15: pd.DataFrame):
    """Biztonságosabb SHORT pullback setup keresése futures piacon."""
    try:
        row5 = _last(df5)
        row15 = _last(df15)
    except Exception as exc:
        return RejectedSetup(symbol, market, f"ADAT_HIBA: {exc}")

    close = float(row5["close"])
    ema25 = float(row5["ema_25"])
    atr14 = float(row5["atr_14"])
    rsi14 = float(row5["rsi_14"])
    macd_hist = float(row5["macd_hist"])

    if atr14 <= 0:
        return RejectedSetup(symbol, market, "ATR_HIBA: ATR nem pozitív")

    if not _short_trend_ok(row5, row15):
        return RejectedSetup(symbol, market, "SHORT_TREND_NEM_OK: 5m és 15m EMA trend nem egyezik")

    if not (34 <= rsi14 <= 58):
        return RejectedSetup(symbol, market, f"SHORT_RSI_NEM_OK: RSI={rsi14:.2f}, elvárt 34-58")

    if macd_hist > 0:
        return RejectedSetup(symbol, market, f"SHORT_MACD_NEM_OK: MACD histogram pozitív {macd_hist:.6f}")

    if not _volume_ok(row5):
        return RejectedSetup(symbol, market, "SHORT_VOLUME_GYENGE: volume < 0.75 * volume_ma_20")

    entry_low = ema25 - 0.20 * atr14
    entry_high = ema25 + 0.35 * atr14

    # FOMO-védelem: ha az ár már túl mélyen van a pullback zónához képest, nincs short belépő.
    if close < entry_low - 0.80 * atr14:
        return RejectedSetup(symbol, market, "SHORT_FOMO_VESZELY: ár túl messze van az EMA25 pullback zónától")

    swing_high = _recent_swing_high(df5, 20)
    sl = max(swing_high, entry_high + 0.90 * atr14)
    entry_mid = (entry_low + entry_high) / 2.0
    risk = sl - entry_mid

    if risk <= 0:
        return RejectedSetup(symbol, market, "SHORT_SL_HIBA: SL nem az entry felett van")

    tp1 = entry_mid - risk
    tp2 = entry_mid - 2.0 * risk
    rr = (entry_mid - tp2) / risk

    return TradeSetup(
        symbol=symbol,
        market=market,  # type: ignore[arg-type]
        direction="SHORT",
        trend="Csökkenő trend: 5m és 15m EMA7 < EMA25 < EMA99",
        entry_low=_round_price(entry_low),
        entry_high=_round_price(entry_high),
        tp1=_round_price(tp1),
        tp2=_round_price(tp2),
        sl=_round_price(sl),
        rr=round(rr, 2),
        reason=(
            "Pullback SHORT: trend egyezik, RSI kontrollált, MACD negatív, "
            "belépő csak EMA25 körüli zónában."
        ),
        invalidation="5m zárás EMA99 felett vagy 15m trend törése; SL érintése után setup érvénytelen.",
    )
```



---

## Kódfájl: `trade_logger.py`


```python
from __future__ import annotations

import csv
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from models import TradeSetup


class TradeLogger:
    """Egyszerű CSV naplózó PowerSell setupokhoz.

    Alapértelmezett mappa: logs/
    Fájl: powersell_setups.csv
    """

    def __init__(self, log_dir: str | Path = "logs", filename: str = "powersell_setups.csv"):
        self.log_dir = Path(log_dir)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.path = self.log_dir / filename
        self._ensure_header()

    def _ensure_header(self) -> None:
        if self.path.exists() and self.path.stat().st_size > 0:
            return

        fields = [
            "timestamp_budapest",
            "symbol",
            "market",
            "direction",
            "trend",
            "entry_low",
            "entry_high",
            "tp1",
            "tp2",
            "sl",
            "rr",
            "reason",
            "invalidation",
        ]
        with self.path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fields)
            writer.writeheader()

    def log_setup(self, setup: TradeSetup) -> Path:
        row = asdict(setup)
        row["timestamp_budapest"] = datetime.now(ZoneInfo("Europe/Budapest")).strftime("%Y-%m-%d %H:%M:%S")

        fields = [
            "timestamp_budapest",
            "symbol",
            "market",
            "direction",
            "trend",
            "entry_low",
            "entry_high",
            "tp1",
            "tp2",
            "sl",
            "rr",
            "reason",
            "invalidation",
        ]
        with self.path.open("a", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fields)
            writer.writerow(row)
        return self.path
```



---

## Kódfájl: `portfolio_manager.py`


```python
from __future__ import annotations

from binance_public import BinancePublicClient
from indicators import add_indicators
from models import TradeSetup, RejectedSetup
from risk_manager import RiskManager
from strategy_pullback import long_pullback_setup, short_pullback_setup

class PortfolioManager:
    def __init__(self, client: BinancePublicClient, risk: RiskManager):
        self.client = client
        self.risk = risk

    def _data(self, symbol: str, market: str):
        api_market = "futures" if market == "FUTURES" else "spot"
        df5 = add_indicators(self.client.klines(symbol, "5m", api_market, 300))
        df15 = add_indicators(self.client.klines(symbol, "15m", api_market, 300))
        return df5, df15

    def scan_symbol(self, symbol: str, market: str):
        df5, df15 = self._data(symbol, market)

        candidates = [
            long_pullback_setup(symbol, market, df5, df15),
        ]

        if market == "FUTURES":
            candidates.append(short_pullback_setup(symbol, market, df5, df15))

        accepted: list[TradeSetup] = []
        rejected: list[RejectedSetup | str] = []

        for c in candidates:
            if isinstance(c, TradeSetup):
                ok, reason = self.risk.validate_setup(c)
                if ok:
                    accepted.append(c)
                else:
                    rejected.append(f"{c.symbol} {c.market} {c.direction}: {reason}")
            else:
                rejected.append(c)

        accepted.sort(key=lambda x: x.rr, reverse=True)
        return accepted, rejected

    def scan_all(self, symbols: list[str], enable_spot: bool, enable_futures: bool):
        all_setups: list[TradeSetup] = []
        all_rejected = []

        for symbol in symbols:
            if enable_spot:
                try:
                    setups, rejected = self.scan_symbol(symbol, "SPOT")
                    all_setups.extend(setups)
                    all_rejected.extend(rejected)
                except Exception as exc:
                    all_rejected.append(f"{symbol} SPOT hiba: {exc}")

            if enable_futures:
                try:
                    setups, rejected = self.scan_symbol(symbol, "FUTURES")
                    all_setups.extend(setups)
                    all_rejected.extend(rejected)
                except Exception as exc:
                    all_rejected.append(f"{symbol} FUTURES hiba: {exc}")

        all_setups.sort(key=lambda x: x.rr, reverse=True)
        return all_setups, all_rejected
```



---

## Kódfájl: `main.py`


```python
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from config import SETTINGS
from binance_public import BinancePublicClient
from risk_manager import RiskManager
from portfolio_manager import PortfolioManager
from trade_logger import TradeLogger

def print_setup(setup, size):
    print("\n" + "=" * 72)
    print(f"{setup.symbol} | {setup.market} | {setup.direction}")
    print("=" * 72)
    print(f"1. Trend: {setup.trend}")
    print("2. Van-e belépő vagy nincs: VAN, de csak limit/pullback zónában")
    print(f"3. Belépő zóna: {setup.entry_low} - {setup.entry_high}")
    print(f"4. TP célok: TP1 {setup.tp1} | TP2 {setup.tp2}")
    print(f"5. SL szint: {setup.sl}")
    print(f"6. Érvénytelenítés: {setup.invalidation}")
    print(f"RR: {setup.rr}")
    print(f"Javasolt méret becslés: qty={size['qty']} | notional≈{size['notional']} USDC | risk≈{size['risk_usdc']} USDC")
    print(f"Ok: {setup.reason}")

def main():
    now = datetime.now(ZoneInfo("Europe/Budapest")).strftime("%Y-%m-%d %H:%M:%S")
    print(f"Balázs Trading System v1 | Magyar idő: {now}")
    print(f"DRY_RUN: {SETTINGS.dry_run} | SPOT: {SETTINGS.enable_spot} | FUTURES: {SETTINGS.enable_futures}")
    print(f"Szimbólumok: {', '.join(SETTINGS.symbols)}")
    print(f"Minimum RR: {SETTINGS.min_rr} | Max leverage: {SETTINGS.max_leverage}x")
    print("-" * 72)

    if not SETTINGS.dry_run:
        raise SystemExit("Biztonsági tiltás: v1-ben az éles kötés nincs engedélyezve. DRY_RUN maradjon true.")

    client = BinancePublicClient(
        spot_base_url=SETTINGS.spot_base_url,
        futures_base_url=SETTINGS.futures_base_url,
    )

    risk = RiskManager(
        account_equity_usdc=SETTINGS.account_equity_usdc,
        max_daily_loss_pct=SETTINGS.max_daily_loss_pct,
        max_risk_per_trade_pct=SETTINGS.max_risk_per_trade_pct,
        max_leverage=SETTINGS.max_leverage,
        min_rr=SETTINGS.min_rr,
    )

    manager = PortfolioManager(client, risk)
    logger = TradeLogger()

    setups, rejected = manager.scan_all(
        list(SETTINGS.symbols),
        enable_spot=SETTINGS.enable_spot,
        enable_futures=SETTINGS.enable_futures,
    )

    if not setups:
        print("\nNINCS JÓ BELÉPŐ.")
        print("Ok: nincs tiszta pullback + minimum 1:2 RR setup.")
    else:
        print(f"\nTalált setupok: {len(setups)}")
        for setup in setups[:3]:
            size = risk.suggested_position_size(setup)
            print_setup(setup, size)
            logger.log_setup(setup)

    print("\nElutasított / kihagyott setupok röviden:")
    for item in rejected[:20]:
        if hasattr(item, "symbol"):
            print(f"- {item.symbol} {item.market}: {item.reason}")
        else:
            print(f"- {item}")

    print("\nKész. Ez még figyelő, nem éles kereskedő.")

if __name__ == "__main__":
    main()
```



---

# C) Következő ellenőrzési pont

1. Projektforrásban legyen bent ez a mesterfájl.
2. Töröld a `*.pyc` fájlokat.
3. Töröld a ZIP-eket a forrásból.
4. Ha futtatni akarod a gépen, a `.py` fájlok maradjanak külön fájlként is.
5. Első futtatás után a teljes terminál logot másold be Annának.

**Végső szabály:** ha nincs log, nincs javítás. Ha nincs valid setup, nincs trade.
