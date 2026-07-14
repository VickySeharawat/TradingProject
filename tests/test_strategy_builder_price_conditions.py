from __future__ import annotations

from datetime import datetime, timedelta

from trading_ai.data_engine.indian_market_data import OhlcCandle
from trading_ai.strategy_builder.backtester import frames_from_candles
from trading_ai.strategy_builder.price_conditions import evaluate_price_condition
from trading_ai.strategy_builder.schema import validate_strategy_definition


def candles(closes: list[float]) -> list[OhlcCandle]:
    start = datetime(2026, 1, 1)
    return [
        OhlcCandle(
            symbol="BTCUSD",
            interval_start=start + timedelta(minutes=index),
            interval_seconds=60,
            open=value - 0.25,
            high=value + 0.5,
            low=value - 0.5,
            close=value,
            volume_delta=10,
            oi=0,
            vwap=value - 0.1,
            tick_count=1,
        )
        for index, value in enumerate(closes)
    ]


def price_rule(**changes) -> dict:
    rule = {
        "id": "price",
        "type": "price_condition",
        "enabled": True,
        "required": True,
        "timeframe": "1m",
        "source": "close",
        "reference": {"type": "ema", "period": 3},
        "normalization": "percent",
        "minimum_distance": 0,
        "direction_mode": "trend",
        "operator": "supports_direction",
        "weight": 100,
    }
    rule.update(changes)
    return rule


def test_price_vs_ema_supports_trend_and_reversion_direction() -> None:
    rows = candles([100, 100, 100, 105])

    trend = evaluate_price_condition(price_rule(), rows)
    reversion = evaluate_price_condition(price_rule(direction_mode="reversion"), rows)

    assert trend["direction"] == "bullish"
    assert reversion["direction"] == "bearish"
    assert trend["values"]["actual_price"] == 105
    assert trend["values"]["normalized_distance"] > 0


def test_price_breakout_uses_prior_range_and_distance_gate() -> None:
    rows = candles([100, 101, 99, 102, 105])
    rule = price_rule(
        reference={"type": "rolling_range", "lookback": 4},
        minimum_distance=1.0,
    )

    evidence = evaluate_price_condition(rule, rows)

    assert evidence["direction"] == "bullish"
    assert evidence["values"]["upper_reference"] == 102.5
    assert evidence["values"]["normalized_distance"] > 1.0


def test_price_rule_is_schema_valid_and_available_in_candle_frames() -> None:
    definition = {
        "schema_version": "strategy_builder.v1",
        "id": "price_strategy",
        "name": "Price Strategy",
        "market": "crypto",
        "status": "draft",
        "symbols": ["BTCUSD"],
        "condition_groups": [{
            "id": "entry",
            "stage": "entry",
            "operator": "ALL",
            "minimum_score": 100,
            "rules": [price_rule()],
        }],
        "risk_policy": {"stop_loss": 10, "target": 20},
        "execution": {"mode": "paper", "live_enabled": False},
    }
    validate_strategy_definition(definition)

    frames = frames_from_candles(definition, candles([100, 100, 101, 102]), symbol="BTCUSD")

    assert frames[-1]["rule_values"]["price"]["available"] is True
    assert frames[-1]["rule_values"]["price"]["direction"] == "bullish"
