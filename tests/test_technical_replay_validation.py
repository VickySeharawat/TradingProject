from datetime import datetime, timedelta

from trading_ai.data_engine.indian_market_data import OhlcCandle
from trading_ai.data_engine.technical_replay import CandleTechnicalReplayValidator


def test_candle_replay_validator_reports_deterministic_warmed_technicals():
    started_at = datetime(2026, 6, 2, 9, 15)
    candles = [
        _candle(started_at + timedelta(minutes=index), close=float(index + 1))
        for index in range(35)
    ]

    report = CandleTechnicalReplayValidator().validate(candles)
    summary = report["symbols"]["BANKNIFTY"]

    assert summary["candle_count"] == 35
    assert summary["ordered_input"] is True
    assert summary["duplicate_intervals"] == 0
    assert summary["mixed_intervals"] is False
    assert summary["deterministic"] is True
    assert summary["fully_warmed"] is True
    assert summary["promotion_ready"] is True
    assert summary["promotion_blockers"] == []
    assert summary["latest"]["ema_fast"] == 29.5
    assert summary["latest"]["macd_signal"] == 7.0
    assert summary["latest"]["supertrend_direction"] == "bullish"
    assert summary["volume_profile"]["bucket_size"] == 50
    assert summary["volume_profile"]["point_of_control"] == 0


def test_candle_replay_validator_reports_quality_issues_without_hiding_warmup():
    started_at = datetime(2026, 6, 2, 9, 15)
    candles = [
        _candle(started_at, close=100, interval_seconds=60),
        _candle(started_at, close=101, interval_seconds=60),
        _candle(started_at + timedelta(minutes=1), close=102, interval_seconds=300),
    ]

    summary = CandleTechnicalReplayValidator().validate(candles)["symbols"]["BANKNIFTY"]

    assert summary["duplicate_intervals"] == 1
    assert summary["mixed_intervals"] is True
    assert summary["deterministic"] is True
    assert summary["fully_warmed"] is False
    assert summary["promotion_ready"] is False
    assert "duplicate candle intervals detected" in summary["promotion_blockers"]
    assert "mixed candle intervals detected" in summary["promotion_blockers"]
    assert "technical indicators are not fully warmed" in summary["promotion_blockers"]


def _candle(
    interval_start: datetime,
    *,
    close: float,
    interval_seconds: int = 60,
) -> OhlcCandle:
    return OhlcCandle(
        symbol="BANKNIFTY",
        interval_start=interval_start,
        interval_seconds=interval_seconds,
        open=close,
        high=close + 1,
        low=close - 1,
        close=close,
        volume_delta=100,
        oi=1000,
        vwap=close,
    )
