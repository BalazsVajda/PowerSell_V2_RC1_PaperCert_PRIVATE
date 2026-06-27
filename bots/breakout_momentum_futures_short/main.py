from __future__ import annotations

from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from bots._shared.bootstrap import BotSpec, run_bot

BOT_SPEC = BotSpec(
    bot_id="breakout_momentum_futures_short",
    strategy="breakout_momentum",
    market="FUTURES",
    side="SHORT",
)


def main(argv=None) -> int:
    return run_bot(BOT_SPEC, argv)


if __name__ == "__main__":
    raise SystemExit(main())
