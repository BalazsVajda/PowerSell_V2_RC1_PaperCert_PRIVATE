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
