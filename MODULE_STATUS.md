# Modul státusz - PowerSell V1.4

## Bekapcsolva

| Modul | Állapot | Megjegyzés |
|---|---:|---|
| Scanner | ON | Publikus Binance adat, API kulcs nélkül |
| Loop mód | ON | 60 mp ajánlott, 30 mp gyors mód |
| Lezárt gyertya szűrés | ON | Nincs alakuló gyertya/repaint alapú paper döntés |
| Risk Manager | ON | 700 USDC paper tőke, 1% risk, napi -3% stop |
| Trade Logger | ON | Accepted / rejected / paper / error / audit log |
| Paper Broker | ON | Pending order, fill, TP1, TP2, SL, BE kezelés |
| Spot | ON | Csak LONG setup |
| Futures paper | ON | LONG + SHORT, szimulált leverage, nincs éles order |
| Offline smoke test | ON | Internet nélkül is tesztelhető |

## Kikapcsolva

| Modul | Állapot | Miért? |
|---|---:|---|
| Execution Agent | OFF | Éles kereskedés még nem engedélyezett |
| Binance private API | OFF | API kulcs még nem kell |
| Auto live order | OFF | Paper validáció előtt tilos |
| Slack Agent | OFF | Következő fejlesztési fázis |
| Anna Supervisor kódmodul | OFF | Szabályszinten megvan, kódmodulként később |
| Backtest motor | OFF | Paper után külön fázis |

## Jelenlegi döntés

Biztonságos V1.4 állapot:

```text
scanner + loop + risk + logger + paper ON
execution + private API + live order OFF
```
