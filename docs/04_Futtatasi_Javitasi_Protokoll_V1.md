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
