from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path

MIN_LOOP_INTERVAL_SECONDS = 30
DEFAULT_LOOP_INTERVAL_SECONDS = 60
REQUIRED_PYTHON_MAJOR = 3
REQUIRED_PYTHON_MINOR = 13
HEAVY_RUNTIME_MODULES = [
    "binance_public",
    "paper_broker",
    "paper_state_store",
    "pandas",
    "numpy",
    "requests",
]

# Runtime safety hooks live in runtime_app.py:
# evaluate_market_data_health
# LIVE_MARKET_DATA_REQUIRED
# from symbol_universe import build_symbol_universe
# build_symbol_universe(


class PowerSellArgumentParser(argparse.ArgumentParser):
    pass


def build_arg_parser() -> argparse.ArgumentParser:
    parser = PowerSellArgumentParser(description="PowerSell V2 MULTI-STRATEGY ENGINE - paper-only, live order alapbol tiltva")
    parser.add_argument("--offline", action="store_true", help="Halozat nelkuli demo adatokkal fut")
    parser.add_argument("--reset-paper", action="store_true", help="Torli es ujrainditja a paper allapotot. Loop modban csak az elso ciklus elott fut.")
    parser.add_argument("--confirm-reset-paper", action="store_true", help="Megerosites a paper allapot explicit resetjehez.")
    parser.add_argument("--show-paper-state", action="store_true", help="Paper allapot megjelenitese loop inditasa nelkul.")
    parser.add_argument("--validate-paper-state", action="store_true", help="Paper allapot checksum es konzisztencia ellenorzese loop nelkul.")
    parser.add_argument("--recover-paper-state", action="store_true", help="Paper allapot helyreallitasa primary/backup/event replay alapjan loop nelkul.")
    parser.add_argument("--strategy-report", action="store_true", help="Strategia teljesitmeny riport loop inditasa nelkul.")
    parser.add_argument("--strategy-report-json", action="store_true", help="Strategia teljesitmeny riport JSON formaban loop inditasa nelkul.")
    parser.add_argument("--promotion-status", action="store_true", help="Strategia promotion statuszok loop inditasa nelkul.")
    parser.add_argument("--rebuild-strategy-performance", action="store_true", help="Strategia teljesitmeny allapot ujraepitese idempotensen.")
    parser.add_argument("--strategy-name", default="", help="Egy strategia szurese riport/rebuild parancsokhoz.")
    parser.add_argument("--import-run-data", metavar="MAPPA", help="Stabil run logok read-only importja kulon elemzesi mappaba.")
    parser.add_argument("--analyze-run-data", metavar="MAPPA", help="Stabil run logok read-only elemzese kulon elemzesi mappaba.")
    parser.add_argument("--run-performance-report", metavar="MAPPA", help="Imported run performance riport keszitese loop inditasa nelkul.")
    parser.add_argument("--download-historical-data", action="store_true", help="Historikus adatletoltes eloellenorzes; automatikus letoltest nem indit.")
    parser.add_argument("--validate-historical-data", action="store_true", help="Historikus adatok integritas ellenorzese loop nelkul.")
    parser.add_argument("--replay", action="store_true", help="Historikus replay futtatasa fixture vagy megadott adatokon.")
    parser.add_argument("--walk-forward", action="store_true", help="Walk-forward bontas es validacios riport.")
    parser.add_argument("--replay-report", action="store_true", help="Replay riport ujrageneralasa/futtatasa loop nelkul.")
    parser.add_argument("--compare-replay-paper", action="store_true", help="Replay vs paper osszehasonlito riport.")
    parser.add_argument("--symbols", default="", help="Vesszovel elvalasztott symbol lista replay parancsokhoz.")
    parser.add_argument("--start-date", default="", help="Replay kezdo datum YYYY-MM-DD.")
    parser.add_argument("--end-date", default="", help="Replay zaro datum YYYY-MM-DD.")
    parser.add_argument("--historical-market", choices=["spot", "futures"], default="spot", help="Historikus Binance public market: spot vagy futures.")
    parser.add_argument("--historical-intervals", default="1m,3m,5m,15m", help="Historikus intervallumok: 1m,3m,5m,15m.")
    parser.add_argument("--confirm-historical-download", action="store_true", help="Explicit megerosites valodi public historical letolteshez.")
    parser.add_argument("--resume-historical-download", action="store_true", help="Historikus letoltes folytatasa az utolso valid gyertya utan.")
    parser.add_argument("--check-binance-readonly", action="store_true", help="Binance read-only credential es permission check loop nelkul.")
    parser.add_argument("--check-binance-ed25519", action="store_true", help="Binance Ed25519 read-only credential check loop nelkul.")
    parser.add_argument("--binance-account-snapshot", action="store_true", help="Binance read-only account snapshot keszitese loop nelkul.")
    parser.add_argument("--reconcile-binance-account", action="store_true", help="Binance account read-only reconciliation report loop nelkul.")
    parser.add_argument("--binance-symbol", default="BTCUSDC", help="Binance USER_DATA olvasasi symbol, alap: BTCUSDC.")
    parser.add_argument("--binance-key-type", choices=["ed25519", "hmac"], default="", help="Binance read-only kulcs tipus: ed25519 vagy hmac.")
    parser.add_argument("--verify-binance-time", action="store_true", help="Binance server time drift ellenorzes loop nelkul.")
    parser.add_argument("--store-binance-readonly-credential", action="store_true", help="Binance read-only credential tarolasa explicit megerositessel.")
    parser.add_argument("--remove-binance-readonly-credential", action="store_true", help="Binance read-only credential torlese explicit megerositessel.")
    parser.add_argument("--confirm-binance-credential-change", action="store_true", help="Explicit megerosites Binance read-only credential store/remove muvelethez.")
    parser.add_argument("--private-key-file", default="", help="Ed25519 private key fajl utvonala credential store muvelethez; a kulcs tartalma nem kerul argv-ba.")
    parser.add_argument("--scan-only", action="store_true", help="Csak scanner, nem rak le uj paper ordert")
    parser.add_argument("--max-print-rejects", type=int, default=20, help="Konzolra irt rejectek szama")
    parser.add_argument("--loop", action="store_true", help="Folyamatos scanner + paper trade mod")
    parser.add_argument("--check-live-readiness", action="store_true", help="Live readiness gate ellenorzes order kuldes nelkul")
    parser.add_argument("--quick-scalp", action="store_true", help="Paper-only quick scalp pullback strategia futtatasa")
    parser.add_argument("--breakout-momentum", action="store_true", help="Paper-only breakout momentum strategia futtatasa")
    parser.add_argument(
        "--mode",
        choices=["paper", "shadow", "testnet", "live-dry-run", "live"],
        default="paper",
        help="Futtatasi mod. Alapertelmezett: paper. A live mod CLI-bol tiltva van.",
    )
    parser.add_argument(
        "--interval-seconds",
        type=int,
        default=DEFAULT_LOOP_INTERVAL_SECONDS,
        help="Loop ciklusok kozotti ido masodpercben. Biztonsagi minimum: 30 mp. Javasolt: 60 mp.",
    )
    parser.add_argument("--max-cycles", type=int, default=0, help="Loop ciklus limit. 0 = nincs limit, Ctrl+C allitja le.")
    parser.add_argument("--diagnose-help-imports", action="store_true", help=argparse.SUPPRESS)
    return parser


def normalize_interval(seconds: int) -> int:
    try:
        value = int(seconds)
    except (TypeError, ValueError):
        value = DEFAULT_LOOP_INTERVAL_SECONDS
    if value < MIN_LOOP_INTERVAL_SECONDS:
        print(f"FIGYELEM: {value} mp tul gyors. Biztonsagi minimum: {MIN_LOOP_INTERVAL_SECONDS} mp. Erre allitva.")
        return MIN_LOOP_INTERVAL_SECONDS
    return value


def cli_mode(args: argparse.Namespace) -> str:
    return str(getattr(args, "mode", "paper")).upper().replace("-", "_")


def print_header(
    offline: bool,
    *,
    cycle: int | None = None,
    loop_interval: int | None = None,
    mode: str = "PAPER",
    market_data_header: dict | None = None,
    paper_equity_usdc: float | None = None,
) -> None:
    market_data_header = market_data_header or {}
    title = "PowerSell V2 MULTI-STRATEGY ENGINE"
    cycle_text = f" | ciklus: {cycle}" if cycle is not None else ""
    print("=" * 78)
    print(f"{title}{cycle_text} | Magyar ido: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print("=" * 78)
    print(f"MODE={mode}")
    print(f"MARKET_DATA_SOURCE={'OFFLINE_FIXTURE' if offline else 'LIVE_BINANCE_PUBLIC'}")
    print(f"OFFLINE={offline}")
    print(f"last_1m_candle_time={market_data_header.get('last_1m_candle_time', '')}")
    print(f"last_5m_candle_time={market_data_header.get('last_5m_candle_time', '')}")
    print(f"data_age_seconds={market_data_header.get('data_age_seconds', '')}")
    shown_equity = 700.0 if paper_equity_usdc is None else float(paper_equity_usdc)
    print(f"Toke: {shown_equity:.2f} USDC paper | napi stop: -21.00 USDC")
    print("Trade risk: max 7.00 USDC/trade | minimum RR: 2.00")
    print("SPOT: True | FUTURES: True | EXECUTION: False")
    print(f"SCANNER: True | PAPER: True | OFFLINE: {offline}")
    if loop_interval is not None:
        print(f"LOOP: True | INTERVAL: {loop_interval} mp | Leallitas: Ctrl+C")
    print("-" * 78)


def runtime_paths() -> list[Path]:
    data_root = Path("C:/PowerSellDataV2")
    return [data_root / "state" / "paper_state.json", data_root / "logs", data_root / "runtime"]


def onedrive_runtime_guard(mode: str) -> bool:
    unsafe = [path for path in runtime_paths() if any("onedrive" in part.lower() for part in Path(path).parts)]
    if not unsafe:
        return True
    print("ONEDRIVE_RUNTIME_PATH_UNSAFE")
    for path in unsafe:
        print(f"- path: {path}")
    if str(mode).upper().replace("-", "_") in {"LIVE", "TESTNET", "LIVE_DRY_RUN"}:
        print("can_place_live_order=false")
        return False
    return True


def _diagnose_imports() -> int:
    loaded = {name: name in sys.modules for name in HEAVY_RUNTIME_MODULES}
    print(json.dumps({"heavy_runtime_modules": loaded}, sort_keys=True))
    return 0


def python_baseline_ok(version_info: tuple[int, int, int] | None = None) -> bool:
    version_info = version_info or (sys.version_info.major, sys.version_info.minor, sys.version_info.micro)
    return version_info[0] == REQUIRED_PYTHON_MAJOR and version_info[1] == REQUIRED_PYTHON_MINOR


def python_runtime_label(version_info: tuple[int, int, int] | None = None) -> str:
    version_info = version_info or (sys.version_info.major, sys.version_info.minor, sys.version_info.micro)
    return f"{version_info[0]}.{version_info[1]}.{version_info[2]}"


def enforce_python_baseline(version_info: tuple[int, int, int] | None = None) -> None:
    if python_baseline_ok(version_info):
        return
    print("UNSUPPORTED_PYTHON_VERSION")
    print("Required: Python 3.13.x")
    print(f"Detected: Python {python_runtime_label(version_info)}")
    raise SystemExit(1)


def _run_strategy_performance_command(args: argparse.Namespace) -> int | None:
    if not any(
        (
            args.strategy_report,
            args.strategy_report_json,
            args.promotion_status,
            args.rebuild_strategy_performance,
        )
    ):
        return None
    from strategy_performance_tracker import (
        load_strategy_performance,
        print_strategy_report,
        rebuild_strategy_performance,
        strategy_performance_is_stale,
    )

    project_root = Path(__file__).resolve().parent
    selected = str(getattr(args, "strategy_name", "") or "").strip() or None
    report_stale = strategy_performance_is_stale(project_root)

    if args.rebuild_strategy_performance or report_stale:
        state = rebuild_strategy_performance(project_root, strategy_name=selected)
        if report_stale and not args.rebuild_strategy_performance:
            print("STRATEGY_REPORT_REBUILT: source logs are newer than cached state")
    else:
        state = load_strategy_performance(project_root)
        if selected:
            if selected not in state.strategies:
                state = rebuild_strategy_performance(project_root, strategy_name=selected)
            else:
                state.strategies = {selected: state.strategies[selected]}
    if args.strategy_report_json:
        print(json.dumps({"generated_at": state.generated_at, "auto_weighting": state.auto_weighting, "strategies": state.strategies}, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    if args.promotion_status:
        print("PROMOTION STATUS:")
        for name, item in state.strategies.items():
            promotion = item.get("promotion", {})
            print(f"- {name}: {promotion.get('promotion_status', 'PAPER_PROBATION')} | action={promotion.get('recommended_action', '')} | reason={promotion.get('reason', '')} | live_blocked={promotion.get('live_blocked', True)}")
        print("AUTO_STRATEGY_WEIGHTING=false")
        print("LIVE_BLOCKED invariant=true")
        return 0
    print_strategy_report(state)
    print(f"Report: {project_root / 'reports' / 'strategy_performance_report.md'}")
    return 0


def _run_import_command(args: argparse.Namespace) -> int | None:
    source = args.import_run_data or args.analyze_run_data or args.run_performance_report
    if not source:
        return None
    from run_data_importer import import_run_data, print_import_result

    command = "import"
    if args.analyze_run_data:
        command = "analyze"
    if args.run_performance_report:
        command = "report"
    result = import_run_data(source, command=command)
    print_import_result(result)
    return 1 if result.source_changed_during_import else 0



def _run_binance_readonly_command(args: argparse.Namespace) -> int | None:
    if not any((
        args.check_binance_readonly,
        args.check_binance_ed25519,
        args.binance_account_snapshot,
        args.reconcile_binance_account,
        args.verify_binance_time,
        args.store_binance_readonly_credential,
        args.remove_binance_readonly_credential,
    )):
        return None
    from binance_account_reader import BinanceAccountReader, write_snapshot
    from config import DATA_ROOT
    from binance_account_reconciler import reconcile_account
    from binance_permission_guard import check_readonly_permissions, print_readonly_check
    from binance_signed_client import BinanceSignedReadOnlyClient
    from credential_store_windows import (
        CredentialStoreError,
        credential_acl_warning,
        credential_audit,
        credential_store_reason,
        load_binance_read_credentials,
        prompt_binance_readonly_credential,
        remove_binance_readonly_credential,
        store_binance_readonly_credential,
    )

    if args.remove_binance_readonly_credential:
        try:
            removed = remove_binance_readonly_credential(confirm=args.confirm_binance_credential_change)
            print("BINANCE READ-ONLY CREDENTIAL REMOVE:")
            print(f"- removed: {str(removed).lower()}")
            print("EXECUTION=False")
            print("LIVE_BLOCKED=true")
            return 0
        except CredentialStoreError as exc:
            print(str(exc))
            print("EXECUTION=False")
            print("LIVE_BLOCKED=true")
            return 1

    expected_key_type = args.binance_key_type.upper() if args.binance_key_type else ("ED25519" if args.check_binance_ed25519 else "")
    if args.store_binance_readonly_credential:
        try:
            if not args.confirm_binance_credential_change:
                raise CredentialStoreError("EXPLICIT_CONFIRMATION_REQUIRED")
            key_type = expected_key_type or "ED25519"
            creds_to_store = prompt_binance_readonly_credential(key_type=key_type, private_key_file=args.private_key_file)
            path = store_binance_readonly_credential(creds_to_store, confirm=args.confirm_binance_credential_change)
            print("BINANCE READ-ONLY CREDENTIAL STORE:")
            print(f"- path: {path}")
            print(f"- key_type: {creds_to_store.normalized_key_type}")
            print("- private_key_written_to_console: false")
            if credential_acl_warning():
                print("CREDENTIAL_ACL_WARNING")
            print("EXECUTION=False")
            print("LIVE_BLOCKED=true")
            return 0
        except CredentialStoreError as exc:
            print(str(exc))
            print("EXECUTION=False")
            print("LIVE_BLOCKED=true")
            return 1

    creds = load_binance_read_credentials(required_key_type=expected_key_type or None)
    audit = credential_audit(creds)
    if creds is None:
        check = check_readonly_permissions(None, required_key_type=expected_key_type or None)
        print_readonly_check(check, audit)
        reason = credential_store_reason() or "BINANCE_READONLY_CREDENTIALS_MISSING"
        print(reason)
        if args.check_binance_ed25519:
            print("BINANCE_READONLY_AUTH_FAILED")
        print("EXECUTION=False")
        print("LIVE_BLOCKED=true")
        return 0
    if expected_key_type and creds.normalized_key_type != expected_key_type:
        print("BINANCE_READONLY_AUTH_FAILED")
        print("EXECUTION=False")
        print("LIVE_BLOCKED=true")
        return 1
    if args.check_binance_ed25519 and creds.normalized_key_type != "ED25519":
        print("BINANCE_READONLY_AUTH_FAILED")
        print("HMAC_KEY_DEPRECATED")
        print("EXECUTION=False")
        print("LIVE_BLOCKED=true")
        return 1
    client = BinanceSignedReadOnlyClient(creds)
    reader = BinanceAccountReader(client)
    if args.verify_binance_time:
        result = client.verify_time_drift()
        print("BINANCE TIME CHECK:")
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        print("EXECUTION=False")
        print("LIVE_BLOCKED=true")
        return 0 if result.get("ok") else 1
    if args.check_binance_readonly or args.check_binance_ed25519:
        check = check_readonly_permissions(reader, required_key_type=expected_key_type or None)
        print_readonly_check(check, audit)
        if client.warnings:
            for warning in client.warnings:
                print(warning)
        return 0
    if args.binance_account_snapshot:
        snapshot = reader.snapshot(symbol=args.binance_symbol)
        path = write_snapshot(DATA_ROOT / "logs", snapshot)
        print("BINANCE ACCOUNT SNAPSHOT:")
        print(f"- path: {path}")
        print(f"- source: {snapshot.source}")
        print("EXECUTION=False")
        print("LIVE_BLOCKED=true")
        return 0
    if args.reconcile_binance_account:
        snapshot = reader.snapshot(symbol=args.binance_symbol)
        report = reconcile_account(snapshot, {})
        print("BINANCE ACCOUNT RECONCILIATION:")
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2, sort_keys=True))
        print("EXECUTION=False")
        print("LIVE_BLOCKED=true")
        return 0
    return 0

def _run_historical_command(args: argparse.Namespace) -> int | None:
    if not any((args.download_historical_data, args.validate_historical_data, args.replay, args.walk_forward, args.replay_report, args.compare_replay_paper)):
        return None
    from binance_historical_downloader import (
        DownloadPlan,
        HistoricalDownloadLimitExceeded,
        HistoricalDownloadRefused,
        download_historical_data,
    )
    from historical_data_loader import load_historical_bundle
    from historical_data_schema import DEFAULT_SYMBOLS, ReplayRequest
    from replay_engine import compare_replay_paper, run_replay
    from replay_report import write_replay_reports
    from walk_forward_validator import run_walk_forward

    symbols = tuple(part.strip().upper() for part in (args.symbols or ",".join(DEFAULT_SYMBOLS[:1])).split(",") if part.strip())
    intervals = tuple(part.strip() for part in str(args.historical_intervals or "1m,3m,5m,15m").split(",") if part.strip())
    data_root = Path(os.getenv("POWERSELL_HISTORICAL_DATA_DIR", "C:/PowerSellHistoricalData"))
    output_root = Path(os.getenv("POWERSELL_BACKTEST_DIR", "C:/PowerSellBacktests"))
    start_date = args.start_date or "1970-01-01"
    end_date = args.end_date or "2100-01-01"
    if args.download_historical_data:
        plan = DownloadPlan(
            symbols=symbols,
            market=args.historical_market,
            intervals=intervals,
            start_date=start_date,
            end_date=end_date,
            output_root=data_root,
            resume=bool(args.resume_historical_download),
            confirm=bool(args.confirm_historical_download),
        )
        try:
            result = download_historical_data(plan)
        except HistoricalDownloadRefused as exc:
            print("HISTORICAL_DOWNLOAD_REFUSED")
            print("reason=CONFIRMATION_FLAG_MISSING")
            print("EXECUTION=False")
            return 0
        except HistoricalDownloadLimitExceeded:
            print("HISTORICAL_DOWNLOAD_LIMIT_EXCEEDED")
            print("EXECUTION=False")
            return 1
        print("HISTORICAL DOWNLOAD COMPLETE:")
        print(f"- download_id: {result.download_id}")
        print(f"- manifest: {result.manifest_path}")
        print("source=BINANCE_PUBLIC_HISTORICAL")
        print("EXECUTION=False")
        print("LIVE_BLOCKED=true")
        return 0 if result.manifest.get("validation_status") == "READY" else 1
    if args.validate_historical_data:
        bundle = load_historical_bundle(data_root, symbols=symbols, markets=(args.historical_market.upper(),), timeframes=intervals, start_date=start_date, end_date=end_date, require_all=False)
        print("HISTORICAL DATA VALIDATION:")
        print(json.dumps({"valid": bundle.valid, "issues": bundle.issues, "manifest": bundle.manifest_dicts()}, ensure_ascii=False, indent=2, sort_keys=True))
        return 0 if bundle.valid else 1
    request = ReplayRequest(data_root=data_root, output_root=output_root, symbols=symbols, start_date=start_date, end_date=end_date, strategy_name=str(getattr(args, "strategy_name", "") or ""))
    if args.walk_forward:
        payload = run_walk_forward(request)
        print("WALK-FORWARD:")
        print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
        print("AUTO_PARAMETER_OPTIMIZATION=false")
        print("LIVE_BLOCKED=true")
        print("EXECUTION=False")
        return 0
    result = run_replay(request)
    if args.compare_replay_paper:
        comparison = compare_replay_paper(result.payload.get("performance", {}))
        result.payload["replay_vs_paper"] = comparison
        write_replay_reports(result.output_dir, result.payload)
    print("REPLAY:")
    print(f"- run_id: {result.run_id}")
    print(f"- output_dir: {result.output_dir}")
    print(f"- no_lookahead_valid: {str(result.payload.get('no_lookahead_valid')).lower()}")
    print("AUTO_PARAMETER_OPTIMIZATION=false")
    print("LIVE_BLOCKED=true")
    print("EXECUTION=False")
    for name, item in result.payload.get("performance", {}).items():
        metrics = item.get("metrics", {})
        print(f"- {name}: trades={metrics.get('trades_closed', 0)}, expectancy_r={metrics.get('expectancy_r', 0)}, PF={metrics.get('profit_factor', 0)}")
    return 0 if result.payload.get("no_lookahead_valid") else 1


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    if getattr(args, "diagnose_help_imports", False):
        return _diagnose_imports()
    if args.reset_paper and not getattr(args, "confirm_reset_paper", False):
        print("PAPER RESET REFUSED: confirmation flag missing")
        return 0
    enforce_python_baseline()
    print(f"PYTHON_RUNTIME={python_runtime_label()}")
    print("PYTHON_BASELINE_OK=true")
    import_exit = _run_import_command(args)
    if import_exit is not None:
        return import_exit
    binance_exit = _run_binance_readonly_command(args)
    if binance_exit is not None:
        return binance_exit
    historical_exit = _run_historical_command(args)
    if historical_exit is not None:
        return historical_exit
    performance_exit = _run_strategy_performance_command(args)
    if performance_exit is not None:
        return performance_exit
    from runtime_app import run_parsed_args

    return run_parsed_args(args)


if __name__ == "__main__":
    raise SystemExit(main())
