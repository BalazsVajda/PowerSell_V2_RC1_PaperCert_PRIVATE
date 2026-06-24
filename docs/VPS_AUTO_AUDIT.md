# PowerSell VPS Auto-Audit Loop v1

## Cél

A futási lánc rögzített sorrendje:

```text
1000 ciklus → audit → javítási javaslat → tesztkapu → emberi jóváhagyás → újraindítás
```

A supervisor kizárólag **paper** módban indítja a PowerSellt. Saját kódját nem módosítja, paramétert nem optimalizál automatikusan, és jóváhagyás nélkül nem indít újabb batch-et.

A PowerSell meglévő `--loop` és `--max-cycles` kapcsolóit használja, ezért a kereskedési cikluslogikát nem duplázza meg.

## Mit ellenőriz az audit?

Az audit a batch előtt eltárolt fájloffsetek alapján csak az új naplórekordokat elemzi. Ellenőrzi többek között:

- pontosan lefutott-e az elvárt ciklusszám;
- van-e hiányzó vagy duplikált ciklus;
- sikeres volt-e a processz kilépése;
- érvényes és olvasható-e a paper state;
- sérült-e a state continuity vagy strategy enablement invariant;
- megjelent-e execution/live jogosultságot engedő flag;
- vannak-e ismétlődő runtime hibák;
- romlott-e a market-data health;
- túl magas-e a `NO_CANDIDATE` arány;
- meghaladja-e a ciklusidő a beállított intervallumot;
- elegendő-e a VPS szabad lemezterülete és memóriája;
- sérült vagy csonkolt-e valamelyik auditnapló.

Kimenetek batchenként:

```text
/var/lib/powersell/reports/auto_audit/<batch_id>/audit_report.json
/var/lib/powersell/reports/auto_audit/<batch_id>/audit_report.md
/var/lib/powersell/reports/auto_audit/<batch_id>/patch_proposal.md
/var/lib/powersell/reports/auto_audit/<batch_id>/test_report.json
/var/lib/powersell/reports/auto_audit/<batch_id>/approval_request.json
```

A JSON az elsődleges gépi rekord. A Markdown az emberi átnézéshez készül.

## Kötelező tesztkapu

Minden batch után, illetve minden patch után ez a három ellenőrzés fut:

1. `python main.py --validate-paper-state`
2. `python -m pytest -q`
3. izolált, offline, egyciklusos smoke test külön adatkönyvtárban

A `validate-paper-state` a valódi paper adatkönyvtárat ellenőrzi. A teljes `pytest` és az offline smoke test egymástól is elkülönített, ideiglenes adatkönyvtárban fut, ezért nem írhatják felül a VPS valódi paper state-jét vagy naplóit.

A jóváhagyás a tesztelt forráskód SHA-256 fingerprintjéhez kötött. Ha a kód a teszt után megváltozik, a jóváhagyás elutasításra kerül, és újra kell futtatni a `test` parancsot.

Ha jóváhagyás előtt kódváltozás történt, a supervisor a jóváhagyás után 75-ös kóddal kilép. A systemd újraindítja, így az új Python-kód töltődik be a következő batch előtt.

## Fail-closed újraindítási szabály

A supervisor nem feltételezi automatikusan, hogy egy korábbi futás biztonságosan befejeződött.

- Ha induláskor `RUNNING` állapotot talál, azt `INTERRUPTED_REVIEW_REQUIRED` állapotra váltja, és nem indít új batch-et.
- `TEST_FAILED`, `RETEST_REQUIRED`, `REJECTED`, `INTERRUPTED_REVIEW_REQUIRED` vagy ismeretlen állapot esetén a szolgáltatás biztonságosan megáll.
- Elutasított vagy sikertelen batch után nincs automatikus továbblépés. A folytatáshoz kézi vizsgálat, szükség esetén javítás, majd `test` és új jóváhagyás kell.
- A controller state kézi törlése vagy nullázása nem elfogadott helyreállítási módszer.

## Első VPS telepítés

A példában a kód helye `/opt/powersell`, az adat helye `/var/lib/powersell`.

```bash
sudo useradd --system --home /opt/powersell --shell /usr/sbin/nologin powersell
sudo mkdir -p /opt/powersell /var/lib/powersell /etc/powersell
sudo chown -R powersell:powersell /opt/powersell /var/lib/powersell
```

Másold vagy klónozd a repót `/opt/powersell` alá, majd Python 3.13-mal:

```bash
sudo -u powersell python3.13 -m venv /opt/powersell/.venv
sudo -u powersell /opt/powersell/.venv/bin/python -m pip install --upgrade pip
sudo -u powersell /opt/powersell/.venv/bin/python -m pip install -r /opt/powersell/requirements.txt
sudo -u powersell /opt/powersell/.venv/bin/python -m pip install "pytest>=8.0.0"
```

Telepítsd a konfigurációt és a szolgáltatást:

```bash
sudo cp /opt/powersell/deploy/powersell-auto-audit.env.example /etc/powersell/powersell.env
sudo chmod 600 /etc/powersell/powersell.env
sudo cp /opt/powersell/deploy/powersell-auto-audit.service /etc/systemd/system/powersell-auto-audit.service
sudo systemctl daemon-reload
sudo systemctl enable --now powersell-auto-audit.service
```

Állapot és napló:

```bash
sudo systemctl status powersell-auto-audit.service
sudo journalctl -u powersell-auto-audit.service -f
sudo -u powersell /opt/powersell/.venv/bin/python /opt/powersell/vps_auto_audit.py \
  --project-root /opt/powersell --data-dir /var/lib/powersell status
```

## Javítás és újratesztelés

Az audit `patch_proposal.md` fájlja csak javaslat. A javítás külön Git branchben vagy PR-ben készüljön. A supervisor nem írhatja át a kódot.

Patch után:

```bash
sudo -u powersell /opt/powersell/.venv/bin/python /opt/powersell/vps_auto_audit.py \
  --project-root /opt/powersell --data-dir /var/lib/powersell \
  test --batch-id <batch_id>
```

## Jóváhagyás

Tiszta audit és sikeres teszt esetén:

```bash
sudo -u powersell /opt/powersell/.venv/bin/python /opt/powersell/vps_auto_audit.py \
  --project-root /opt/powersell --data-dir /var/lib/powersell \
  approve --batch-id <batch_id> --approver Balazs
```

Kritikus auditmegállapítás esetén az alapértelmezett jóváhagyás tiltott. Csak a gyökérok rendezése és a tesztkapu után használható az explicit kockázat-elfogadás:

```bash
sudo -u powersell /opt/powersell/.venv/bin/python /opt/powersell/vps_auto_audit.py \
  --project-root /opt/powersell --data-dir /var/lib/powersell \
  approve --batch-id <batch_id> --approver Balazs \
  --accept-critical --reason "A gyökérok javítva, a teljes tesztkapu sikeresen lefutott."
```

Ez nem kerülőút. A parancs auditnyomot hagy arról, ki, mikor és milyen indokkal engedélyezte a folytatást.

Elutasítás:

```bash
sudo -u powersell /opt/powersell/.venv/bin/python /opt/powersell/vps_auto_audit.py \
  --project-root /opt/powersell --data-dir /var/lib/powersell \
  reject --batch-id <batch_id> --approver Balazs --reason "További vizsgálat szükséges."
```

## Időigény

60 másodperces intervallumnál 1000 ciklus elméleti minimuma körülbelül 16 óra 40 perc, ehhez hozzáadódik az egyes ciklusok feldolgozási ideje és a tesztkapu. 30 másodpercnél az elméleti minimum körülbelül 8 óra 20 perc, de a PowerSell biztonsági minimuma miatt ennél rövidebb intervallum nem engedélyezett.

## Biztonsági invariánsok

- `--mode paper` rögzített.
- `DRY_RUN=true` kötelező.
- `ENABLE_EXECUTION=false` kötelező.
- Paper state automatikus resetje nincs.
- A teljes pytest nem használhatja a valódi paper adatkönyvtárat.
- Félbeszakadt, sikertelen, újratesztelést igénylő vagy elutasított állapotból nincs automatikus új batch.
- Automatikus kódmódosítás nincs.
- Automatikus paraméter-optimalizálás nincs.
- Kódváltozás után új teszt kötelező.
- Minden új batchhez emberi jóváhagyás kell.
- A VPS konfigurációs fájlba Binance withdrawal vagy live-trading jogosultságú kulcs nem kerülhet.
