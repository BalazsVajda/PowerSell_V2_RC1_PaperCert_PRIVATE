from __future__ import annotations

import os
import subprocess
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
EXPECTED_BRANCH = "codex/aggressive-symbol-cooldown-v1"
DATA_DIR = Path(r"C:\PowerSellDataV2_AGGRESSIVE_SYMBOL_COOLDOWN_V1")


def current_branch() -> str:
    result = subprocess.run(
        ["git", "branch", "--show-current"],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    return result.stdout.strip()


def main() -> int:
    branch = current_branch()
    if branch != EXPECTED_BRANCH:
        raise SystemExit(f"WRONG_BRANCH: {branch}; required={EXPECTED_BRANCH}")

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    os.environ["POWERSELL_DATA_DIR"] = str(DATA_DIR)
    os.environ["MAX_RISK_PER_TRADE_PCT"] = "1.3"
    os.environ["DRY_RUN"] = "true"
    os.environ["ENABLE_EXECUTION"] = "false"
    os.environ["LIVE_TRADING_ENABLED"] = "false"
    os.environ["QUICK_SCALP_ENABLED"] = "true"
    os.environ["BREAKOUT_MOMENTUM_ENABLED"] = "true"
    os.environ["PYTHONUTF8"] = "1"

    from aggressive_paper_profile import activate_aggressive_paper_profile

    profile = activate_aggressive_paper_profile()

    from config import SETTINGS
    from main import main as powersell_main

    if SETTINGS.enable_execution:
        raise SystemExit("LIVE_EXECUTION_MUST_REMAIN_DISABLED")
    if abs(SETTINGS.max_risk_per_trade_pct - 1.3) > 1e-9:
        raise SystemExit(f"RISK_CONFIG_FAILED: {SETTINGS.max_risk_per_trade_pct}")

    print("=" * 78)
    print("AGGRESSIVE SYMBOL COOLDOWN V1 READY")
    print(f"profile={profile['profile']}")
    print(f"branch={branch}")
    print(f"data_dir={DATA_DIR}")
    print(f"global_risk_pct={SETTINGS.max_risk_per_trade_pct}")
    print(f"global_risk_usdc={SETTINGS.trade_risk_limit_usdc:.2f}")
    print("max_trades_per_symbol_per_day=2")
    print("two_consecutive_losses_cooldown_minutes=120")
    print("three_too_extended_cooldown_minutes=30")
    print("spot_short_target=FUTURES_PAPER")
    print("paper_order_creation=true")
    print("scan_only=false")
    print("live_execution=false")
    print("cycles=1400")
    print("interval_seconds=30")
    print("=" * 78)

    validation = powersell_main(["--validate-paper-state"])
    if validation != 0:
        return validation

    return powersell_main(
        [
            "--mode",
            "paper",
            "--quick-scalp",
            "--breakout-momentum",
            "--loop",
            "--max-cycles",
            "1400",
            "--interval-seconds",
            "30",
        ]
    )


if __name__ == "__main__":
    raise SystemExit(main())
