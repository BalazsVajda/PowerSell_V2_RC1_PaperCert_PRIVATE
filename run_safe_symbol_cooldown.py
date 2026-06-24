from __future__ import annotations

import argparse
import os
import subprocess
import time
from pathlib import Path

from safe_run_guard import (
    backup_runtime_bundle,
    has_active_state,
    load_state,
    read_marker,
    state_counts,
    write_marker,
)

PROJECT_ROOT = Path(__file__).resolve().parent
EXPECTED_BRANCH = "codex/safe-runner-v1"
DATA_DIR = Path(r"C:\PowerSellDataV2_AGGRESSIVE_SYMBOL_COOLDOWN_V1")
STATE_PATH = DATA_DIR / "state" / "paper_state.json"
MARKER_PATH = DATA_DIR / "runtime" / "safe_runner_session.json"
DEFAULT_CYCLES = 100
DEFAULT_INTERVAL_SECONDS = 90
DEFAULT_RECOVERY_CYCLES = 10
DEFAULT_RECOVERY_INTERVAL_SECONDS = 90


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "PowerSell safe aggressive paper runner with automatic "
            "recovery-only gate."
        )
    )
    parser.add_argument("--cycles", type=int, default=DEFAULT_CYCLES)
    parser.add_argument(
        "--interval-seconds",
        type=int,
        default=DEFAULT_INTERVAL_SECONDS,
    )
    parser.add_argument(
        "--recovery-cycles",
        type=int,
        default=DEFAULT_RECOVERY_CYCLES,
    )
    parser.add_argument(
        "--recovery-interval-seconds",
        type=int,
        default=DEFAULT_RECOVERY_INTERVAL_SECONDS,
    )
    parser.add_argument("--preflight-only", action="store_true")
    return parser.parse_args()


def current_branch() -> str:
    result = subprocess.run(
        ["git", "branch", "--show-current"],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise SystemExit("GIT_BRANCH_CHECK_FAILED")
    return result.stdout.strip()


def configure_environment() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    os.environ["POWERSELL_DATA_DIR"] = str(DATA_DIR)
    os.environ["MAX_RISK_PER_TRADE_PCT"] = "1.3"
    os.environ["DRY_RUN"] = "true"
    os.environ["ENABLE_EXECUTION"] = "false"
    os.environ["LIVE_TRADING_ENABLED"] = "false"
    os.environ["QUICK_SCALP_ENABLED"] = "true"
    os.environ["BREAKOUT_MOMENTUM_ENABLED"] = "true"
    os.environ["POWERSELL_PORTFOLIO_SYMBOL_GOVERNOR"] = "true"
    os.environ["PYTHONUTF8"] = "1"


def reset_runtime_guard() -> None:
    try:
        import runtime_app

        runtime_app.ACTIVE_STATE_CONTINUITY_GUARD = None
    except Exception:
        pass


def run_recovery_gate(
    powersell_main,
    *,
    max_cycles: int,
    interval_seconds: int,
) -> bool:
    state = load_state(STATE_PATH)
    if not has_active_state(state):
        return True

    print("RECOVERY_ONLY_REQUIRED")
    for cycle in range(1, max_cycles + 1):
        pending, open_ = state_counts(state)
        print(
            f"RECOVERY_CYCLE={cycle} pending={pending} open={open_} "
            "new_orders=false"
        )
        exit_code = powersell_main(
            [
                "--mode",
                "paper",
                "--scan-only",
                "--quick-scalp",
                "--breakout-momentum",
                "--max-cycles",
                "1",
            ]
        )
        reset_runtime_guard()
        if exit_code != 0:
            print(f"RECOVERY_CYCLE_FAILED={exit_code}")
            return False

        state = load_state(STATE_PATH)
        if not has_active_state(state):
            print("RECOVERY_COMPLETE")
            return True

        if cycle < max_cycles:
            time.sleep(interval_seconds)

    pending, open_ = state_counts(state)
    print(
        "RECOVERY_INCOMPLETE: "
        f"pending={pending} open={open_}; normal paper loop refused"
    )
    return False


def main() -> int:
    args = parse_args()
    if args.cycles <= 0:
        raise SystemExit("CYCLES_MUST_BE_POSITIVE")
    if args.interval_seconds < 60:
        raise SystemExit("SAFE_INTERVAL_MINIMUM_IS_60_SECONDS")
    if args.recovery_cycles <= 0:
        raise SystemExit("RECOVERY_CYCLES_MUST_BE_POSITIVE")
    if args.recovery_interval_seconds < 60:
        raise SystemExit("RECOVERY_INTERVAL_MINIMUM_IS_60_SECONDS")

    branch = current_branch()
    if branch != EXPECTED_BRANCH:
        raise SystemExit(
            f"WRONG_BRANCH: {branch}; required={EXPECTED_BRANCH}"
        )

    configure_environment()
    previous_marker = read_marker(MARKER_PATH)
    if previous_marker.get("status") == "RUNNING":
        print("UNCLEAN_SHUTDOWN_DETECTED")
        print(
            f"previous_started_at={previous_marker.get('started_at_utc', '')}"
        )

    backup = backup_runtime_bundle(DATA_DIR)
    marker = {
        "status": "RUNNING",
        "branch": branch,
        "started_at_utc": __import__("datetime").datetime.now(
            __import__("datetime").timezone.utc
        ).isoformat(timespec="seconds"),
        "cycles": args.cycles,
        "interval_seconds": args.interval_seconds,
        "backup": str(backup),
    }
    write_marker(MARKER_PATH, marker)

    exit_code = 1
    final_status = "FAILED"
    try:
        from aggressive_paper_profile import activate_aggressive_paper_profile

        profile = activate_aggressive_paper_profile()

        from config import SETTINGS
        from main import main as powersell_main

        if SETTINGS.enable_execution:
            raise SystemExit("LIVE_EXECUTION_MUST_REMAIN_DISABLED")
        if abs(SETTINGS.max_risk_per_trade_pct - 1.3) > 1e-9:
            raise SystemExit(
                f"RISK_CONFIG_FAILED: {SETTINGS.max_risk_per_trade_pct}"
            )

        print("=" * 78)
        print("POWERSELL SAFE PAPER RUNNER V1 READY")
        print(f"profile={profile['profile']}")
        print(f"branch={branch}")
        print(f"data_dir={DATA_DIR}")
        print(f"backup={backup}")
        print(f"cycles={args.cycles}")
        print(f"interval_seconds={args.interval_seconds}")
        print("automatic_recovery_gate=true")
        print("portfolio_symbol_daily_limit=2")
        print("portfolio_loss_cooldown_minutes=120")
        print("paper_order_creation=true")
        print("live_execution=false")
        print("=" * 78)

        validation = powersell_main(["--validate-paper-state"])
        reset_runtime_guard()
        if validation != 0:
            exit_code = validation
            return validation

        if not run_recovery_gate(
            powersell_main,
            max_cycles=args.recovery_cycles,
            interval_seconds=args.recovery_interval_seconds,
        ):
            final_status = "RECOVERY_INCOMPLETE"
            exit_code = 2
            return 2

        if args.preflight_only:
            final_status = "PREFLIGHT_COMPLETE"
            exit_code = 0
            return 0

        exit_code = powersell_main(
            [
                "--mode",
                "paper",
                "--quick-scalp",
                "--breakout-momentum",
                "--loop",
                "--max-cycles",
                str(args.cycles),
                "--interval-seconds",
                str(args.interval_seconds),
            ]
        )
        final_status = "CLEAN_EXIT" if exit_code == 0 else "FAILED"
        return exit_code
    finally:
        marker["status"] = final_status
        marker["exit_code"] = exit_code
        write_marker(MARKER_PATH, marker)


if __name__ == "__main__":
    raise SystemExit(main())
