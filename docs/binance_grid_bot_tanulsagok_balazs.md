# Binance Grid Bot tanulságok – Balázs forrásanyag

## Cél
Ez a dokumentum forrásanyagként használható a ChatGPT / Projekt tudásbázisban.  
Feladata: a korábbi Binance spot grid bot képekből levont tanulságok rögzítése, hogy a jövőbeni bot- és trade-elemzések következetesebbek legyenek.

Ez nem pénzügyi tanács. A végső döntést mindig Balázs hozza meg.

---

## Kiinduló adatok
A képek alapján ezek a korábbi spot grid botok szerepeltek:

| Pár | Range | Grid | Mód | Tőke | Eredmény |
|---|---:|---:|---|---:|---:|
| ETH/USDC | 1,990 – 2,100 | 8 | Aritmetikai | 200.59 USDC | +7.48 USDC / +3.72% |
| SOL/USDC | 81.80 – 86.00 | 8 | Aritmetikai | 157.78 USDC | +5.71 USDC / +3.62% |
| ETH/USDC | 1,935 – 2,015 | 8 | Aritmetikai | 200 USDC | +3.99 USDC / +1.99% |
| ETH/USDC | 1,870.18 – 2,084.22 | 25 | Aritmetikai | 200.36 USDC | +3.11 USDC / +1.55% |
| SOL/USDC | 83.50 – 90.00 | 10 | Aritmetikai | 145.10 USDC | +1.84 USDC / +1.27% |
| BNB/USDC | 620 – 650 | 9 | Aritmetikai | 163.68 USDC | +1.54 USDC / +0.94% |
| DOGE/USDC | 0.095 – 0.110 | 30 | Aritmetikai | 149.46 USDC | +1.16 USDC / +0.77% |
| ADA/USDC | 0.247 – 0.252 | 6 | Aritmetikai | 58.28 USDC | +0.43 USDC / +0.73% |

---

## Legjobb eredmények

### 1. ETH/USDC – 1,990–2,100
- Profit: +7.48 USDC / +3.72%
- Gridprofit: +6.20 USDC
- Ez volt a legerősebb bot.
- A range elég szűk volt, a grid szám nem volt túl magas.
- Jó volatilitás, jó oldalazó mozgás.

### 2. SOL/USDC – 81.80–86.00
- Profit: +5.71 USDC / +3.62%
- Gridprofit: +3.66 USDC
- Szintén erős bot.
- SOL jól működött szűkebb oldalazó tartományban.

### 3. ETH/USDC – 1,935–2,015
- Profit: +3.99 USDC / +1.99%
- Rövidebb és tisztább range.
- Jó, de nem olyan erős, mint az 1,990–2,100-as ETH setup.

---

## Fő tanulságok

### Ami jól működött
1. ETH/USDC és SOL/USDC adta a legjobb eredményeket.
2. A szűkebb, jól kiválasztott range jobb volt, mint a túl széles range.
3. A 8–12 grid közötti beállítás működött a legjobban.
4. Aritmetikai mód jobb volt ezeknél a rövidebb, oldalazó range botoknál.
5. A 150–220 USDC tőke elegendő volt teszteléshez.
6. Akkor volt jó a bot, amikor az ár a range közepén vagy alsó-középső részén indult, nem a tetején.

### Ami gyengébb volt
1. A túl sok grid lassította a profitot.
2. A túl széles range miatt kevesebb kötés jött létre.
3. BTC grid bot nem volt ideális a mutatott környezetben.
4. Erős trendes esésben a grid bot könnyen lebegő mínuszba kerül.
5. Ha a gridprofit 0 és csak lebegő veszteség van, a bot rossz környezetben fut.

---

## Preferált spot grid bot minta

### Alapértelmezett kedvenc minta
- Pár: ETH/USDC vagy SOL/USDC
- Tőke: 150–220 USDC
- Mód: Aritmetikai
- Grid: 8–12
- Range szélesség: kb. 4–7%
- Indítás: csak oldalazó vagy enyhén emelkedő piacon
- Kerülendő: nagy piros gyertya után azonnal, pánikesésben, range tetején

### ETH/USDC minta
- Ideális range: kb. 5–6% széles
- Grid: 8–12
- Indítás akkor jobb, ha az ár nem a range tetején van.
- Erős trendes szakadás után várni kell stabilizációt.

### SOL/USDC minta
- Ideális range: kb. 5–7% széles
- Grid: 8–12
- Akkor jó, ha SOL oldalazik és van elég mozgás a range-en belül.

---

## Kerülendő bothelyzetek

Ne indíts botot, ha:
1. Az ár gyorsan esik és nincs stabilizáció.
2. A 15m/1h chart erősen bearish.
3. A range túl széles, és kevés grid van benne.
4. A range túl szűk, de nagy a volatilitás.
5. Az ár a range tetején van.
6. A piacon friss nagy piros gyertya van magas volumennel.
7. A risk/reward nem tiszta.
8. A bot csak azért indulna, mert FOMO van.

---

## Bot ellenőrzési szabályok futás közben

Ha bot fut, mindig ezeket kell nézni:

1. Teljes profit
2. Gridprofit
3. Lebegő profit / veszteség
4. Aktuális ár helyzete a range-ben
5. Hány vételi és eladási grid teljesült
6. Van-e erős trend a range ellen
7. Elérte-e a stop loss vagy take profit közeli szintjét
8. Gridprofit nő-e, vagy csak lebegő veszteség gyűlik

### Jó jel
- Gridprofit folyamatosan nő.
- Az ár a range közepén mozog.
- Nincs nagy trendes kitörés.
- Teljes profit pluszban van.

### Rossz jel
- Gridprofit 0 vagy nagyon kevés.
- Lebegő veszteség nő.
- Ár a range alja felé esik.
- Erős trendes esés van.
- A bot több nap után sem termel.

---

## Döntési logika új botnál

Új spot grid bot előtt a válasz mindig legyen rövid és konkrét:

1. Trend
2. Van-e bot setup vagy nincs
3. Range javaslat konkrét számokkal
4. Grid szám
5. TP / SL
6. Mi érvényteleníti a setupot

Ha nincs tiszta oldalazás vagy rossz a risk/reward, egyértelmű válasz:
**Nincs jó bot belépő.**

---

## Jövőbeni elemzési szabály Balázsnak

Ha Balázs botot akar indítani, legalább ezek kellenek:
- pár neve
- spot vagy futures
- tőke
- idősík: legalább 15m + 1h
- aktuális ár
- range javaslat vagy Binance bot beállító képernyő
- ha futó bot: PNL + Adatok + Nyitott megbízások képek

Ha ezek hiányoznak, előbb rá kell kérdezni, és nem szabad végső botbeállítást adni.

---

## Rövid következtetés

A korábbi botok alapján Balázsnál a legjobb eredményt a szűkebb ETH/USDC és SOL/USDC spot grid botok adták.  
A legjobb minta: **ETH/USDC vagy SOL/USDC, 8–12 grid, aritmetikai mód, 150–220 USDC tőke, kb. 4–7% széles range, oldalazó piacon.**

BTC gridet csak óvatosan, tiszta oldalazásban érdemes használni. Erős esésben vagy bizonytalan piacon nincs jó bot belépő.
