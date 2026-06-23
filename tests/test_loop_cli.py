from argparse import Namespace

from main import build_arg_parser, normalize_interval, MIN_LOOP_INTERVAL_SECONDS


def test_loop_args_parse():
    args = build_arg_parser().parse_args(["--loop", "--interval-seconds", "30", "--max-cycles", "2"])
    assert args.loop is True
    assert args.interval_seconds == 30
    assert args.max_cycles == 2


def test_loop_interval_minimum():
    assert normalize_interval(1) == MIN_LOOP_INTERVAL_SECONDS
    assert normalize_interval(30) == 30
    assert normalize_interval(60) == 60
