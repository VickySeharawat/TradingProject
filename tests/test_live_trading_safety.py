from __future__ import annotations

from trading_ai.config import live_trading_enabled


def test_live_trading_global_switch_defaults_to_disabled(monkeypatch) -> None:
    monkeypatch.delenv("LIVE_TRADING_ENABLED", raising=False)

    assert live_trading_enabled() is False


def test_live_trading_global_switch_is_fail_closed(monkeypatch) -> None:
    for value in ("1", "yes", "enabled", "testnet", "TRUE "):
        monkeypatch.setenv("LIVE_TRADING_ENABLED", value)
        assert live_trading_enabled() is (value == "TRUE ")
