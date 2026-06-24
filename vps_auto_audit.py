"""PowerSell VPS auto-audit command line entrypoint."""

from powersell_auto_audit.cli import main


def run() -> int:
    return main()


if __name__ == "__main__":
    run()
