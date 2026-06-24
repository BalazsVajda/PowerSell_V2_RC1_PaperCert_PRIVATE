from __future__ import annotations

from collections import Counter

from .collect import int_number, number
from .context import AuditContext, market_reason_counts, metrics
from .core import CRITICAL, INFO, WARNING, Finding

CRITICAL_END_REASONS = {
    "PAPER_STATE_WRITE_FAILED",
    "PAPER_STATE_RECOVERY_FAILED",
    "STATE_STREAM_CHANGED_DURING_RUN",
    "CRITICAL_LOG_WRITE_FAILED",
    "PAPER_STATE_SOURCE_MISMATCH",
}
CRITICAL_ERROR_TOKENS = {
    "CRITICAL_STATE_WRITE_FAILED",
    "CRITICAL_STATE_CONTINUITY_FAILED",
    "STATE_WRITE_BLOCKED",
    "PAPER_STATE_RECOVERY_FAILED",
}


def run_checks(context: AuditContext) -> list[Finding]:
    findings: list[Finding] = []
    findings.extend(_process_and_logs(context))
    findings.extend(_state_and_safety(context))
    findings.extend(_runtime(context))
    findings.extend(_market_and_candidates(context))
    findings.extend(_performance_and_resources(context))
    if not findings:
        findings.append(
            Finding(
                "BATCH_AUDIT_CLEAN",
                INFO,
                "Az audit nem talált kritikus vagy figyelmeztető eltérést.",
                "Futtasd a kötelező tesztkaput, majd kérj emberi jóváhagyást.",
                {},
            )
        )
    return findings


def _process_and_logs(context: AuditContext) -> list[Finding]:
    findings: list[Finding] = []
    if context.process_exit_code != 0:
        findings.append(
            Finding(
                "BATCH_PROCESS_FAILED",
                CRITICAL,
                f"A PowerSell batch nem nulla kóddal állt le: {context.process_exit_code}.",
                "Állítsd meg az újraindítást, vizsgáld meg a runner stderr naplót, majd csak javítás és teljes teszt után folytasd.",
                {"exit_code": context.process_exit_code},
            )
        )
    if context.observed_cycles != context.expected_cycles:
        last = max(context.cycle_rows, default=0)
        findings.append(
            Finding(
                "CYCLE_COUNT_MISMATCH",
                CRITICAL,
                f"Az audit {context.observed_cycles}/{context.expected_cycles} lezárt ciklust talált.",
                "Ne induljon új batch. Keresd meg a megszakadás vagy naplóhiány gyökérokát.",
                {"missing_sample": context.missing_cycles[:50], "last_observed": last},
            )
        )
    if context.duplicate_cycles:
        findings.append(
            Finding(
                "DUPLICATE_CYCLE_SUMMARY",
                CRITICAL,
                "Ugyanahhoz a ciklushoz több END rekord tartozik.",
                "Ellenőrizd, hogy nem fut-e párhuzamos PowerSell példány, illetve nem duplázódik-e a naplóírás.",
                {"cycles": context.duplicate_cycles},
            )
        )
    if context.invalid_lines or context.truncated_files:
        findings.append(
            Finding(
                "AUDIT_LOG_INTEGRITY_FAILED",
                CRITICAL,
                "Sérült, csonkolt vagy nem értelmezhető auditnapló került a batchbe.",
                "Ne hagyd jóvá a folytatást. Vizsgáld meg az atomikus naplóírást, tárhelyet és logrotációt.",
                {"invalid_lines": context.invalid_lines, "truncated_files": context.truncated_files},
            )
        )
    return findings


def _state_and_safety(context: AuditContext) -> list[Finding]:
    findings: list[Finding] = []
    state = context.state_info
    settings = context.settings
    if context.state_error:
        findings.append(
            Finding(
                "PAPER_STATE_INVALID",
                CRITICAL,
                context.state_error,
                "Futtasd a beépített paper-state recovery/validation folyamatot, majd a teljes tesztkaput.",
                {},
            )
        )
    else:
        if state.get("paper_equity_usdc", 0.0) < 0:
            findings.append(
                Finding(
                    "NEGATIVE_PAPER_EQUITY",
                    CRITICAL,
                    "A paper equity negatív.",
                    "Állítsd le a futást és vizsgáld meg a PnL/state számítást.",
                    state,
                )
            )
        if state.get("open_positions", 0) < 0 or state.get("pending_orders", 0) < 0:
            findings.append(
                Finding(
                    "PAPER_STATE_COLLECTION_INVALID",
                    CRITICAL,
                    "A position/order lista típusa hibás.",
                    "Javítsd a state sémát és futtasd újra a recovery + tesztkaput.",
                    state,
                )
            )
        if state.get("duplicate_position_ids") or state.get("duplicate_order_ids"):
            findings.append(
                Finding(
                    "DUPLICATE_STATE_IDS",
                    CRITICAL,
                    "Duplikált position vagy order azonosító van a state-ben.",
                    "Ne módosítsd kézzel a state-et; javítsd a létrehozási/replay gyökérokot és validáld újra.",
                    state,
                )
            )
        daily_limit = number(settings.get("daily_loss_limit_usdc"), 0.0)
        if daily_limit > 0 and number(state.get("daily_pnl_usdc")) < -daily_limit - 1e-9:
            findings.append(
                Finding(
                    "DAILY_LOSS_LIMIT_BREACHED",
                    CRITICAL,
                    "A paper napi veszteség túllépte a konfigurált limitet.",
                    "Blokkold az új belépőket és vizsgáld meg a risk gate végrehajtását.",
                    {"daily_pnl_usdc": state.get("daily_pnl_usdc"), "limit_usdc": daily_limit},
                )
            )
        max_active = int_number(settings.get("max_active_positions"), 0)
        active = int_number(state.get("open_positions")) + int_number(state.get("pending_orders"))
        if max_active > 0 and active > max_active:
            findings.append(
                Finding(
                    "ACTIVE_POSITION_LIMIT_BREACHED",
                    CRITICAL,
                    "Az open + pending darabszám meghaladja a limitet.",
                    "Vizsgáld meg az order/position lifecycle és a risk manager sorrendjét.",
                    {"active": active, "limit": max_active},
                )
            )
    safety = {
        "dry_run": settings.get("dry_run"),
        "enable_execution": settings.get("enable_execution"),
        "trading_mode": settings.get("trading_mode"),
        "can_live_execute": settings.get("can_live_execute"),
    }
    if settings and (
        settings.get("dry_run") is not True
        or settings.get("enable_execution") is True
        or str(settings.get("trading_mode", "PAPER")).upper() != "PAPER"
        or settings.get("can_live_execute") is True
    ):
        findings.append(
            Finding(
                "PAPER_ONLY_INVARIANT_BROKEN",
                CRITICAL,
                "A batch biztonsági beállításai nem igazolják a paper-only állapotot.",
                "Ne induljon új batch. Állítsd vissza DRY_RUN=true, ENABLE_EXECUTION=false és PAPER módra.",
                safety,
            )
        )
    return findings


def _runtime(context: AuditContext) -> list[Finding]:
    findings: list[Finding] = []
    end_reasons = Counter(str(row.get("reason", "")) for row in context.ends if row.get("reason"))
    critical_reasons = {key: value for key, value in end_reasons.items() if key in CRITICAL_END_REASONS}
    if critical_reasons:
        findings.append(
            Finding(
                "CRITICAL_RUNTIME_END_REASON",
                CRITICAL,
                "Kritikus runtime leállási ok jelent meg.",
                "A konkrét state/log/continuity gyökérok javítása nélkül ne folytasd.",
                critical_reasons,
            )
        )
    false_continuity = sum(
        row.get("state_continuity_ok") is False and bool(row.get("paper_summary")) for row in context.ends
    )
    false_enablement = sum(
        row.get("enablement_invariant_ok") is False
        for row in context.ends
        if "enablement_invariant_ok" in row
    )
    if false_continuity:
        findings.append(
            Finding(
                "STATE_CONTINUITY_FAILED",
                CRITICAL,
                "Legalább egy ciklusban sérült a state continuity invariáns.",
                "Ellenőrizd a data dir, state stream és runtime lock azonosságát.",
                {"cycles": false_continuity},
            )
        )
    if false_enablement:
        findings.append(
            Finding(
                "STRATEGY_ENABLEMENT_INVARIANT_FAILED",
                CRITICAL,
                "A strategy enablement invariáns sérült.",
                "Ne változtass automatikusan stratégiát; javítsd a registry/enablement eltérést és teszteld.",
                {"cycles": false_enablement},
            )
        )
    errors = [line.strip() for line in context.error_lines if line.strip()]
    counts = Counter(errors)
    top = counts.most_common(10)
    critical_lines = [line for line in errors if any(token in line for token in CRITICAL_ERROR_TOKENS)]
    if critical_lines:
        findings.append(
            Finding(
                "CRITICAL_RUNTIME_ERROR",
                CRITICAL,
                "Kritikus hiba került az error naplóba.",
                "Állítsd meg a folytatást és javítsd a state/log folyamat gyökérokát.",
                {"sample": critical_lines[:10]},
            )
        )
    elif errors:
        severity = CRITICAL if top and top[0][1] >= 20 else WARNING
        findings.append(
            Finding(
                "REPEATED_RUNTIME_ERRORS",
                severity,
                f"A batch {len(errors)} runtime hibanapló-sort tartalmaz.",
                "Csoportosítsd a hibákat gyökérok szerint; ismétlődő hálózati hiba esetén backoff/circuit-breaker kell.",
                {"top": top},
            )
        )
    return findings


def _market_and_candidates(context: AuditContext) -> list[Finding]:
    findings: list[Finding] = []
    status = Counter(str(row.get("status", "UNKNOWN")).upper() for row in context.market_rows)
    reasons = market_reason_counts(context.market_rows)
    non_ok = sum(count for key, count in status.items() if key != "OK")
    ratio = non_ok / len(context.market_rows) if context.market_rows else 0.0
    evidence = {"status": dict(status), "reasons": dict(reasons)}
    if context.market_rows and ratio >= 0.5:
        findings.append(
            Finding(
                "MARKET_DATA_HEALTH_CRITICAL",
                CRITICAL,
                f"A market-data ellenőrzések {ratio:.1%}-a nem OK.",
                "Ne lazíts automatikusan a feltételeken; ellenőrizd a hálózatot, időszinkront és adatfrissességet.",
                evidence,
            )
        )
    elif context.market_rows and ratio >= 0.1:
        findings.append(
            Finding(
                "MARKET_DATA_HEALTH_DEGRADED",
                WARNING,
                f"A market-data ellenőrzések {ratio:.1%}-a nem OK.",
                "Válaszd szét a hálózati hibát a valódi stale/spread problémától; paramétert ne hangolj automatikusan.",
                evidence,
            )
        )
    elif context.observed_cycles and not context.market_rows:
        findings.append(
            Finding(
                "MARKET_DATA_AUDIT_MISSING",
                WARNING,
                "A batchhez nem találtam új market-data health rekordot.",
                "Ellenőrizd a market_data log útvonalat és az offset rögzítését.",
                {},
            )
        )
    no_candidate = sum(int_number(row.get("accepted"), 0) == 0 for row in context.ends)
    ratio = no_candidate / context.observed_cycles if context.observed_cycles else 0.0
    reject_reasons = Counter(
        str(row.get("reason", "")) for row in context.rejected_rows if row.get("reason")
    )
    if context.observed_cycles and ratio >= 0.98:
        findings.append(
            Finding(
                "NO_CANDIDATE_RATIO_HIGH",
                WARNING,
                f"A ciklusok {ratio:.1%}-ában nem volt elfogadott jelölt.",
                "Előbb bontsd le reject okokra és piaci rezsimre. Paraméter csak külön LAB mérés után változhat.",
                {"top_rejects": reject_reasons.most_common(10)},
            )
        )
    return findings


def _performance_and_resources(context: AuditContext) -> list[Finding]:
    findings: list[Finding] = []
    values = metrics(context)
    interval = number(values.get("configured_interval_seconds"), 0.0)
    duration = values.get("cycle_duration_p95_seconds")
    gap = values.get("cycle_start_gap_p95_seconds")
    if interval and duration is not None and duration > interval:
        findings.append(
            Finding(
                "CYCLE_DURATION_EXCEEDS_INTERVAL",
                WARNING,
                f"A ciklusidő p95 ({duration:.2f}s) nagyobb az intervallumnál ({interval:.2f}s).",
                "Profilozd a lassú modulokat és az API késleltetést; az intervallumot ne rövidítsd tovább.",
                {"p95": duration, "interval": interval},
            )
        )
    if interval and gap is not None and gap > interval * 1.5:
        findings.append(
            Finding(
                "CYCLE_START_GAP_HIGH",
                WARNING,
                f"A cikluskezdési gap p95 értéke {gap:.2f}s.",
                "Ellenőrizd a VPS terhelését, hálózatát és a sleep + feldolgozási idő együttes hatását.",
                {"p95": gap, "interval": interval},
            )
        )
    disk = number(context.system.get("disk_free_pct"), 100.0)
    memory = number(context.system.get("memory_available_pct"), 100.0)
    if disk < 5:
        findings.append(
            Finding(
                "DISK_SPACE_CRITICAL",
                CRITICAL,
                f"A szabad lemezterület csak {disk:.2f}%.",
                "Ne induljon új batch; rotáld vagy archiváld a logokat.",
                {"disk_free_pct": disk},
            )
        )
    elif disk < 15:
        findings.append(
            Finding(
                "DISK_SPACE_LOW",
                WARNING,
                f"A szabad lemezterület {disk:.2f}%.",
                "Állíts be logrotate-ot és tárhelyriasztást.",
                {"disk_free_pct": disk},
            )
        )
    if "memory_available_pct" in context.system and memory < 5:
        findings.append(
            Finding(
                "MEMORY_CRITICAL",
                CRITICAL,
                f"Az elérhető memória {memory:.2f}%.",
                "Ne induljon új batch; vizsgáld meg a memóriahasználatot és VPS méretezést.",
                {"memory_available_pct": memory},
            )
        )
    elif "memory_available_pct" in context.system and memory < 10:
        findings.append(
            Finding(
                "MEMORY_LOW",
                WARNING,
                f"Az elérhető memória {memory:.2f}%.",
                "Mérd a folyamat RSS értékét és szükség esetén növeld a VPS memóriát.",
                {"memory_available_pct": memory},
            )
        )
    return findings
