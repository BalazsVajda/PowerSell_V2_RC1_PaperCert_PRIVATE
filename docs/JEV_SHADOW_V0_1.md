# Jev Shadow Supervisor V0.1

## Cél

A Jev integráció kizárólag megfigyelő (shadow) réteg. Nem írhatja felül a PowerSell determinisztikus szabályait, nem nyithat paper pozíciót, és nem küldhet live ordert.

A jelenlegi kontrollsorrend változatlan:

1. scanner / stratégia
2. risk manager és hard szabályok
3. RuleBasedSupervisor V1.5 / meglévő döntési út
4. Jev Shadow Supervisor V0.1 csak párhuzamos értékelésként
5. log + későbbi összehasonlítás

## Alapértelmezett állapot

```text
JEV_SHADOW_ENABLED=false
can_influence_trading=false
can_place_paper_order=false
can_live_execute=false
```

A modul csak akkor hívja a TypeSafe API-t, ha `JEV_SHADOW_ENABLED=true`.

## Környezeti változók

```text
JEV_SHADOW_ENABLED=true
TYPESAFE_API_KEY=<saját TypeSafe API kulcs>
JEV_SHADOW_MODEL=jev-latest
JEV_SHADOW_TIMEOUT_SEC=2.5
```

A `TYPESAFE_API_KEY` soha ne kerüljön commitba. A projekt `.gitignore` szabályai a lokális secret/env fájlokat kizárják.

## Külső API-nak átadható mezők

A modul allowlistet használ. Csak ezek hagyhatják el a PowerSell folyamatot:

- timestamp_hu
- cycle
- symbol
- market
- side
- trend_5m
- trend_15m
- reject_reason
- shadow_reason
- entry / sl / tp1 / tp2 / rr
- paper_equity
- open_positions / pending_positions
- candidate_reason

Ismeretlen mező, callback, broker objektum, kulcs vagy egyéb payload-adat nem kerül a kérésbe.

## Jev kérdések

Egy API-hívásban, egymástól független Choice kérdésekkel:

- action: REJECT / WATCH / PAPER_CANDIDATE / UNCERTAIN
- setup_quality: POOR / MEDIUM / STRONG / UNCERTAIN
- regime_fit: BAD / UNCLEAR / GOOD
- signal_conflict: LOW / MEDIUM / HIGH

A Jev válasza nem execution permission. A `PAPER_CANDIDATE` is csak megfigyelési címke.

## Fail-safe viselkedés

- nincs API kulcs -> UNAVAILABLE, kereskedési út változatlan
- timeout / HTTP / JSON hiba -> ERROR, kereskedési út változatlan
- ismeretlen Choice érték -> UNCERTAIN / DEGRADED
- Jev confidence soha nem írhat felül hard rule-t
- a modul maximum az adott ciklus egy legjobb jelöltjét értékeli, így nem terheli feleslegesen a loopot

## Log

```text
logs/jev_shadow/YYYY-MM-DD_jev_shadow.jsonl
```

Minden rekord tartalmazza:

- a sanitizált input state-et
- baseline döntést
- Jev action / setup_quality / regime_fit / signal_conflict értékeket
- confidence és probability mezőket
- modellt és usage adatot
- a három kötelező false invariantot

## Promotion szabály

Jev nem kaphat döntési jogot attól, hogy technikailag működik.

Kötelező bizonyíték promotion előtt:

1. elegendő shadow minta,
2. Jev döntés összekötése tényleges shadow/paper outcome-mal,
3. összehasonlítás a jelenlegi determinisztikus baseline-nal,
4. expectancy / PF / false-reject / false-allow hatás mérése,
5. külön emberi jóváhagyás,
6. új safety teszt, amely bizonyítja, hogy a Jev továbbra sem kerülheti meg a hard gate-eket.

Addig a Jev kizárólag V0.1 shadow megfigyelő.
