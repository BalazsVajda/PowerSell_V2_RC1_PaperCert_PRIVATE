from __future__ import annotations

import importlib.util
from pathlib import Path

from bots._shared.bootstrap import BOT_SYMBOLS, BotSpec, _set_environment, _validate_arguments

ROOT = Path(__file__).resolve().parents[1]
BOTS_ROOT = ROOT / "bots"

EXPECTED = {
    f"{strategy}_{market}_{side}"
    for strategy in ("pullback_ema25", "quick_scalp", "breakout_momentum")
    for market in ("spot", "futures")
    for side in ("long", "short")
}


def _load_bot_spec(bot_id: str) -> BotSpec:
    path = BOTS_ROOT / bot_id / "main.py"
    module_spec = importlib.util.spec_from_file_location(f"test_{bot_id}", path)
    assert module_spec and module_spec.loader
    module = importlib.util.module_from_spec(module_spec)
    module_spec.loader.exec_module(module)
    return module.BOT_SPEC


def test_exactly_twelve_dedicated_bots_exist():
    actual = {
        path.name
        for path in BOTS_ROOT.iterdir()
        if path.is_dir() and path.name != "_shared" and (path / "main.py").exists()
    }
    assert actual == EXPECTED


def test_every_bot_has_separate_entrypoint_and_runner():
    for bot_id in EXPECTED:
        assert (BOTS_ROOT / bot_id / "main.py").is_file()
        assert (BOTS_ROOT / bot_id / "run.ps1").is_file()
        assert (BOTS_ROOT / bot_id / "run.cmd").is_file()


def test_every_bot_has_fixed_four_symbol_universe_and_500_usdc():
    seen_data_dirs = set()
    for bot_id in EXPECTED:
        spec = _load_bot_spec(bot_id)
        spec.validate()
        assert spec.symbols == BOT_SYMBOLS
        assert spec.paper_equity_usdc == 500.0
        assert spec.risk_per_trade_usdc == 7.0
        assert spec.daily_stop_usdc == 21.0
        assert spec.max_leverage == 5
        assert spec.data_dir not in seen_data_dirs
        seen_data_dirs.add(spec.data_dir)


def test_full_strategy_market_side_matrix_is_present():
    combinations = {
        (spec.strategy, spec.market, spec.side)
        for spec in (_load_bot_spec(bot_id) for bot_id in EXPECTED)
    }
    assert len(combinations) == 12
    assert combinations == {
        (strategy, market, side)
        for strategy in ("pullback_ema25", "quick_scalp_pullback", "breakout_momentum")
        for market in ("SPOT", "FUTURES")
        for side in ("LONG", "SHORT")
    }


def test_only_spot_short_bots_enable_synthetic_spot_short():
    for bot_id in EXPECTED:
        spec = _load_bot_spec(bot_id)
        assert spec.allow_paper_spot_short is (spec.market == "SPOT" and spec.side == "SHORT")


def test_runner_does_not_offer_live_mode_or_reset():
    for bot_id in EXPECTED:
        ps_content = (BOTS_ROOT / bot_id / "run.ps1").read_text(encoding="utf-8").lower()
        cmd_content = (BOTS_ROOT / bot_id / "run.cmd").read_text(encoding="utf-8").lower()
        assert "--mode paper" in ps_content
        assert "--mode paper" in cmd_content
        assert "--mode live" not in ps_content + cmd_content
        assert "--reset-paper" not in ps_content + cmd_content
        assert "notepad" not in cmd_content
        assert "python.exe" in cmd_content


def test_live_and_reset_arguments_are_blocked():
    import pytest
    with pytest.raises(SystemExit):
        _validate_arguments(["--mode", "live"])
    with pytest.raises(SystemExit):
        _validate_arguments(["--reset-paper", "--confirm-reset-paper"])
    _validate_arguments(["--mode", "paper", "--scan-only"])


def test_environment_is_hard_locked_to_paper_and_four_usdc_pairs(monkeypatch):
    spec = _load_bot_spec("quick_scalp_spot_short")
    for key in list(__import__("os").environ):
        if key.startswith("POWERSELL_") or key in {
            "SYMBOLS", "QUICK_SCALP_SYMBOLS", "ENABLE_SPOT", "ENABLE_FUTURES",
            "DRY_RUN", "ENABLE_EXECUTION", "LIVE_BLOCKED", "MAX_SYMBOLS",
        }:
            monkeypatch.delenv(key, raising=False)
    _set_environment(spec)
    import os
    assert os.environ["SYMBOLS"] == "BTCUSDC,ETHUSDC,SOLUSDC,BNBUSDC"
    assert "USDT" not in os.environ["SYMBOLS"]
    assert os.environ["DRY_RUN"] == "true"
    assert os.environ["ENABLE_EXECUTION"] == "false"
    assert os.environ["LIVE_BLOCKED"] == "true"
    assert os.environ["ALLOW_PAPER_SPOT_SHORT"] == "true"
    assert os.environ["POWERSELL_DATA_DIR"].endswith(spec.bot_id)


def test_short_bot_configuration_never_changes_to_long():
    for bot_id in EXPECTED:
        spec = _load_bot_spec(bot_id)
        if bot_id.endswith("_short"):
            assert spec.side == "SHORT"
        if bot_id.endswith("_long"):
            assert spec.side == "LONG"



def test_installed_tool_cmd_launchers_exist():
    tools = ROOT / "dedicated_bots_tools"
    for name in (
        "SMOKE_TEST_ALL_12_BOTS.cmd",
        "START_ALL_12_BOTS_PAPER.cmd",
        "STOP_ALL_12_BOTS_PAPER.cmd",
    ):
        path = tools / name
        assert path.is_file(), name
        content = path.read_text(encoding="utf-8").lower()
        assert "executionpolicy bypass" in content
        assert "notepad" not in content
