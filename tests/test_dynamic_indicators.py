from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from trading_ai.data_engine.indian_market_data import OhlcCandle
from trading_ai.strategy_builder.dynamic_indicators import evaluate_candle_indicator, resample_completed
from trading_ai.strategy_builder.indicator_engine import IndicatorEngine


class FakeCandleStore:
    def __init__(self, rows):
        self.rows = rows
        self.calls = []

    def read_symbol(self, symbol):
        self.calls.append(symbol)
        return [row for row in self.rows if row.symbol == symbol]


def candles(count=50):
    start = datetime(2026, 6, 20, 10, 0)
    return [
        OhlcCandle(
            symbol="BTCUSD",
            interval_start=start + timedelta(minutes=index),
            interval_seconds=60,
            open=100 + index,
            high=102 + index,
            low=99 + index,
            close=101 + index,
            volume_delta=10 + index,
            oi=1000 + index,
            vwap=100.5 + index,
        )
        for index in range(count)
    ]


def test_parameterized_candle_indicators_return_explainable_values() -> None:
    rows = candles()

    ema = evaluate_candle_indicator("ema_9_21", {"fast": 3, "slow": 8}, rows)
    rsi = evaluate_candle_indicator("rsi", {"period": 14}, rows)
    macd = evaluate_candle_indicator("macd", {"fast": 5, "slow": 12, "signal": 4}, rows)
    supertrend = evaluate_candle_indicator("supertrend", {"atr_period": 10, "multiplier": 3}, rows)
    atr = evaluate_candle_indicator("atr", {"period": 14}, rows)
    bands = evaluate_candle_indicator("bollinger_bands", {"period": 20, "deviation": 2}, rows)
    stochastic = evaluate_candle_indicator("stochastic", {"period": 14}, rows)
    adx = evaluate_candle_indicator("adx", {"period": 14}, rows)
    structure = evaluate_candle_indicator("hh_ll_structure", {"lookback": 6}, rows)

    assert ema["direction"] == "bullish"
    assert rsi["value"] == 100
    assert macd["direction"] == "bullish"
    assert supertrend["direction"] == "bullish"
    assert supertrend["values"]["supertrend"] < rows[-1].close
    assert atr["value"] > 0
    assert bands["values"]["upper"] > bands["values"]["middle"]
    assert 0 <= stochastic["value"] <= 100
    assert adx["values"]["plus_di"] > adx["values"]["minus_di"]
    assert structure["direction"] == "bullish"
    assert structure["values"]["higher_high"] is True


def test_price_action_structure_detects_lower_low_lower_high() -> None:
    rows = list(reversed(candles()))

    structure = evaluate_candle_indicator("hh_ll_structure", {"lookback": 6}, rows)

    assert structure["direction"] == "bearish"
    assert structure["values"]["lower_low"] is True
    assert structure["values"]["lower_high"] is True


def test_order_block_retest_and_invalidation_are_explainable() -> None:
    start = datetime(2026, 6, 20, 10, 0)
    rows = [
        OhlcCandle(
            symbol="BTCUSD",
            interval_start=start + timedelta(minutes=index),
            interval_seconds=60,
            open=100,
            high=101,
            low=99,
            close=101,
            volume_delta=10,
            oi=1000,
            vwap=100,
        )
        for index in range(11)
    ]
    rows.append(OhlcCandle("BTCUSD", start + timedelta(minutes=11), 60, 100, 109, 99, 108, 20, 1000, 104, 1))

    retest = evaluate_candle_indicator(
        "order_block_retest",
        {"lookback": 12, "impulse_multiplier": 1.5},
        [*rows, OhlcCandle("BTCUSD", start + timedelta(minutes=12), 60, 110, 112, 108, 111, 18, 1000, 110, 1)],
    )
    invalidation = evaluate_candle_indicator(
        "order_block_invalidation",
        {"lookback": 12, "impulse_multiplier": 1.5},
        [*rows, OhlcCandle("BTCUSD", start + timedelta(minutes=12), 60, 100, 101, 97, 98, 18, 1000, 99, 1)],
    )

    assert retest["direction"] == "bullish"
    assert retest["values"]["retested"] is True
    assert invalidation["direction"] == "bearish"
    assert invalidation["values"]["invalidated"] is True


def test_relative_volume_and_volume_spike_use_completed_candle_baseline() -> None:
    rows = candles(21)
    rows[-1] = OhlcCandle("BTCUSD", rows[-1].interval_start, 60, 120, 125, 119, 124, 90, 1000, 122, 1)

    relative = evaluate_candle_indicator("relative_volume", {"lookback": 20}, rows)
    spike = evaluate_candle_indicator("volume_spike", {"lookback": 20, "threshold": 1.5}, rows)

    assert relative["value"] > 1.5
    assert spike["direction"] == "bullish"
    assert spike["values"]["current_volume"] == 90


def test_indicator_engine_evaluates_strategy_rules_from_completed_candles() -> None:
    result = IndicatorEngine().evaluate_rule(
        {"indicator": "supertrend", "params": {"atr_period": 10, "multiplier": 3}},
        candles(),
    )

    assert result["indicator"] == "supertrend"
    assert result["available"] is True
    assert result["direction"] == "bullish"


def test_indicator_engine_evaluates_rule_from_candle_store_with_evidence_metadata() -> None:
    store = FakeCandleStore(candles())

    evidence = IndicatorEngine().evaluate(
        {"id": "ema_store", "indicator": "ema_9_21", "timeframe": "5m", "operator": "supports_direction", "params": {"fast": 3, "slow": 8}},
        candle_store=store,
        symbol="BTCUSD",
    )

    assert store.calls == ["BTCUSD"]
    assert evidence["rule_id"] == "ema_store"
    assert evidence["source"] == "delta_candlestick_5m"
    assert evidence["symbol"] == "BTCUSD"
    assert evidence["timeframe"] == "5m"
    assert evidence["available"] is True
    assert evidence["is_closed"] is True
    assert evidence["warmup"] == {"required": 32, "available": 10, "passed": False}
    assert evidence["candle_close_time"].endswith("+00:00")


def test_indicator_engine_marks_unsupported_candle_indicators_for_feature_fallback() -> None:
    evidence = IndicatorEngine().evaluate(
        {"id": "orderbook", "indicator": "orderbook_imbalance", "timeframe": "1m", "operator": ">", "value": 0.1},
        candles=candles(),
        symbol="BTCUSD",
    )

    assert evidence["available"] is False
    assert evidence["runtime"] == "unsupported_candle_indicator"
    assert "No completed-candle runtime" in evidence["reason"]


def test_multi_timeframe_resampling_uses_complete_buckets_only() -> None:
    rows = candles(17)

    five_minute = resample_completed(rows, "5m")

    assert len(five_minute) == 3
    assert five_minute[0].open == rows[0].open
    assert five_minute[0].close == rows[4].close
    assert five_minute[-1].interval_seconds == 300


def test_resampling_uses_the_actual_source_interval() -> None:
    source = candles(20)
    five_minute = resample_completed(source, "5m")

    fifteen_minute = resample_completed(five_minute, "15m")

    assert len(fifteen_minute) == 1
    assert fifteen_minute[0].interval_seconds == 900
    assert fifteen_minute[0].open == source[0].open
    assert fifteen_minute[0].close == source[14].close


def test_resampling_rejects_mixed_or_finer_target_intervals() -> None:
    source = candles(10)
    mixed = [*source[:5], OhlcCandle(**{**source[5].__dict__, "interval_seconds": 300})]

    with pytest.raises(ValueError, match="consistent source interval"):
        resample_completed(mixed, "15m")
    with pytest.raises(ValueError, match="Cannot resample"):
        resample_completed(resample_completed(source, "5m"), "1m")
