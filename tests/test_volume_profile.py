from datetime import datetime, timedelta

from trading_ai.data_engine.indian_market_data import OhlcCandle
from trading_ai.data_engine.volume_profile import (
    CandleVolumeProfileCalculator,
    CompletedSessionVolumeProfileRetention,
)


def test_candle_volume_profile_builds_fixed_bucket_poc_lvn_and_value_area():
    started_at = datetime(2026, 6, 2, 9, 15)
    candles = [
        _candle(started_at, close=55610, volume=100),
        _candle(started_at + timedelta(minutes=1), close=55620, volume=200),
        _candle(started_at + timedelta(minutes=2), close=55670, volume=50),
        _candle(started_at + timedelta(minutes=3), close=55710, volume=25),
    ]

    profile = CandleVolumeProfileCalculator().calculate("BANKNIFTY", candles)

    assert profile.bucket_size == 50
    assert profile.total_volume == 375
    assert profile.bucket_count == 3
    assert profile.point_of_control == 55600
    assert profile.high_volume_node == 55600
    assert profile.low_volume_node == 55700
    assert profile.value_area_low == 55600
    assert profile.value_area_high == 55650
    assert profile.latest_price_location == "above_value_area"


def test_candle_volume_profile_uses_configured_override():
    profile = CandleVolumeProfileCalculator(
        bucket_sizes={"BANKNIFTY": 100}
    ).calculate(
        "BANKNIFTY",
        [_candle(datetime(2026, 6, 2, 9, 15), close=55620, volume=100)],
    )

    assert profile.bucket_size == 100
    assert profile.point_of_control == 55600


def test_completed_session_profile_retention_excludes_latest_session_and_reports_migration():
    started_at = datetime(2026, 6, 1, 9, 15)
    retention = CompletedSessionVolumeProfileRetention(max_completed_sessions=2)

    history = retention.summarize(
        "BANKNIFTY",
        [
            _candle(started_at, close=55610, volume=100),
            _candle(started_at + timedelta(days=1), close=55710, volume=100),
            _candle(started_at + timedelta(days=2), close=55810, volume=100),
        ],
    )

    assert [session.session_date.isoformat() for session in history.completed_sessions] == [
        "2026-06-01",
        "2026-06-02",
    ]
    assert history.latest_session_excluded is True
    assert history.value_migration == "value_migrating_higher"
    assert history.expiry_transition_policy == "partitioned_by_derivative_expiry"


def test_completed_session_profile_retention_bounds_history():
    started_at = datetime(2026, 6, 1, 9, 15)

    history = CompletedSessionVolumeProfileRetention(max_completed_sessions=1).summarize(
        "BANKNIFTY",
        [
            _candle(started_at, close=55610, volume=100),
            _candle(started_at + timedelta(days=1), close=55710, volume=100),
            _candle(started_at + timedelta(days=2), close=55810, volume=100),
        ],
    )

    assert [session.session_date.isoformat() for session in history.completed_sessions] == [
        "2026-06-02"
    ]
    assert history.value_migration == "insufficient_completed_sessions"


def test_completed_session_profile_does_not_compare_value_across_expiries():
    started_at = datetime(2026, 6, 23, 9, 15)
    history = CompletedSessionVolumeProfileRetention().summarize(
        "BANKNIFTY",
        [
            _candle(started_at, close=55610, volume=100, expiry="25Jun2026"),
            _candle(
                started_at + timedelta(days=1),
                close=55710,
                volume=100,
                expiry="30Jul2026",
            ),
            _candle(
                started_at + timedelta(days=2),
                close=55810,
                volume=100,
                expiry="30Jul2026",
            ),
        ],
    )

    assert history.value_migration == "expiry_transition_reset"
    assert [row.derivative_expiry for row in history.completed_sessions] == [
        "25Jun2026",
        "30Jul2026",
    ]


def _candle(
    interval_start: datetime,
    *,
    close: float,
    volume: int,
    expiry: str | None = None,
) -> OhlcCandle:
    return OhlcCandle(
        symbol="BANKNIFTY",
        interval_start=interval_start,
        interval_seconds=60,
        open=close,
        high=close + 1,
        low=close - 1,
        close=close,
        volume_delta=volume,
        oi=1000,
        vwap=close,
        derivative_expiry=expiry,
    )
