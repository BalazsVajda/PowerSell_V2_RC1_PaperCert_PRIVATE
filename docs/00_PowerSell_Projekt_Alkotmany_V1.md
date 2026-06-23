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
