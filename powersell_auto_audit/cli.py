from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from .core import bool_env, int_env, python_command
from .gate import approve_batch, reject_batch
from .runner import AutoAuditSupervisor, status_json


def parser() -> argparse.ArgumentParser:
    project_default = Path(__file__).resolve().parents[1]
    root = argparse.ArgumentParser(description="PowerSell VPS Auto-Audit Loop — paper-only")
    root.add_argument("--project-root", default=str(project_default))
    root.add_argument("--data-dir", default=os.getenv("POWERSELL_DATA_DIR", str(project_default / ".powersell-audit-data")))
    root.add_argument("--python", default=sys.executable)
    sub = root.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="Batch futtatás, audit, teszt és jóváhagyási kapu")
    run.add_argument("--cycles", type=int, default=int_env("POWERSELL_AUDIT_CYCLES", 1000))
    run.add_argument("--interval-seconds", type=int, default=int_env("LOOP_INTERVAL_SECONDS", 60))
    run.add_argument("--batch-timeout-seconds", type=int, default=int_env("POWERSELL_AUDIT_BATCH_TIMEOUT_SECONDS", 0))
    run.add_argument("--test-timeout-seconds", type=int, default=int_env("POWERSELL_AUDIT_TEST_TIMEOUT_SECONDS", 1800))
    run.add_argument("--approval-poll-seconds", type=int, default=int_env("POWERSELL_AUDIT_APPROVAL_POLL_SECONDS", 30))
    run.add_argument("--wait-for-approval", action=argparse.BooleanOptionalAction, default=True)
    run.add_argument("--offline", action=argparse.BooleanOptionalAction, default=bool_env("POWERSELL_AUDIT_OFFLINE", False))
    run.add_argument("--quick-scalp", action=argparse.BooleanOptionalAction, default=bool_env("POWERSELL_AUDIT_QUICK_SCALP", True))
    run.add_argument("--breakout-momentum", action=argparse.BooleanOptionalAction, default=bool_env("POWERSELL_AUDIT_BREAKOUT_MOMENTUM", False))
    run.add_argument("--scan-only", action=argparse.BooleanOptionalAction, default=bool_env("POWERSELL_AUDIT_SCAN_ONLY", False))

    test = sub.add_parser("test", help="Tesztkapu újrafuttatása patch után")
    test.add_argument("--batch-id", required=True)
    test.add_argument("--timeout-seconds", type=int, default=int_env("POWERSELL_AUDIT_TEST_TIMEOUT_SECONDS", 1800))

    approve = sub.add_parser("approve", help="Tesztelt batch emberi jóváhagyása")
    approve.add_argument("--batch-id", required=True)
    approve.add_argument("--approver", required=True)
    approve.add_argument("--reason", default="")
    approve.add_argument("--accept-critical", action="store_true")

    reject = sub.add_parser("reject", help="Batch elutasítása")
    reject.add_argument("--batch-id", required=True)
    reject.add_argument("--approver", required=True)
    reject.add_argument("--reason", required=True)

    sub.add_parser("status", help="Supervisor állapot")
    return root


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    supervisor = AutoAuditSupervisor(
        project_root=args.project_root,
        data_dir=args.data_dir,
        python_executable=python_command(args.python),
    )
    try:
        if args.command == "run":
            return supervisor.run_forever(
                cycles=args.cycles,
                interval_seconds=args.interval_seconds,
                offline=args.offline,
                quick_scalp=args.quick_scalp,
                breakout_momentum=args.breakout_momentum,
                scan_only=args.scan_only,
                batch_timeout_seconds=args.batch_timeout_seconds,
                test_timeout_seconds=args.test_timeout_seconds,
                wait_for_approval=args.wait_for_approval,
                approval_poll_seconds=args.approval_poll_seconds,
            )
        if args.command == "test":
            request = supervisor.rerun_test_gate(batch_id=args.batch_id, timeout_seconds=args.timeout_seconds)
            print(f"TEST_GATE batch_id={args.batch_id} passed={str(request['tests_passed']).lower()}")
            return 0 if request["tests_passed"] else 1
        if args.command == "approve":
            decision = approve_batch(
                batch_id=args.batch_id,
                project_root=supervisor.project_root,
                batch_dir=supervisor.batch_dir(args.batch_id),
                approver=args.approver,
                reason=args.reason,
                accept_critical=args.accept_critical,
            )
            print(f"APPROVED batch_id={decision['batch_id']} approver={decision['approver']}")
            return 0
        if args.command == "reject":
            decision = reject_batch(
                batch_id=args.batch_id,
                batch_dir=supervisor.batch_dir(args.batch_id),
                approver=args.approver,
                reason=args.reason,
            )
            print(f"REJECTED batch_id={decision['batch_id']} approver={decision['approver']}")
            return 0
        if args.command == "status":
            print(status_json(supervisor))
            return 0
    except (RuntimeError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    return 2
