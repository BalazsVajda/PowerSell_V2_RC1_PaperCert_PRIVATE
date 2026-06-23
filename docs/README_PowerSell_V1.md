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
