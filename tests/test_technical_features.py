from datetime import datetime, timedelta

from trading_ai.data_engine.feature_engine import FeatureEngine
from trading_ai.models import MarketContext, MarketSnapshot


def test_feature_engine_builds_incremental_technical_indicators_without_duplicate_timestamps():
    engine = FeatureEngine()
    started_at = datetime(2026, 6, 2, 9, 15)
    features = None
    for index in range(35):
        close = float(index + 1)
        features = engine.build(
            MarketContext(
                snapshot=_snapshot(
                    timestamp=started_at + timedelta(minutes=index),
                    close=close,
                )
            )
        )

    assert features is not None
    assert features.technical_history_count == 34
    assert features.ema_fast == 28.5
    assert features.ema_slow == 21.5
    assert features.rsi == 100.0
    assert features.macd == 7.0
    assert features.macd_signal == 7.0
    assert features.atr == 1.0
    assert features.supertrend is not None
    assert features.supertrend < 34
    assert features.supertrend_direction == "bullish"
    assert features.price_history_count == 34
    assert features.range_breakout == "bullish_range_breakout"
    assert features.prior_range_high == 33.0

    replaced = engine.build(
        MarketContext(
            snapshot=_snapshot(
                timestamp=started_at + timedelta(minutes=34),
                close=36.0,
            )
        )
    )

    assert replaced.technical_history_count == 34
    assert replaced.price_history_count == 34
    assert round(replaced.atr or 0, 6) == 1.0

    breakout = engine.build(
        MarketContext(
            snapshot=_snapshot(
                timestamp=started_at + timedelta(minutes=35),
                close=38.0,
            )
        )
    )
    assert breakout.range_breakout == "bullish_range_breakout"


def test_feature_engine_primes_technical_history_after_collector_restart():
    engine = FeatureEngine()
    started_at = datetime(2026, 6, 2, 9, 15)
    engine.prime(
        [
            _snapshot(
                timestamp=started_at + timedelta(minutes=index),
                close=float(index + 1),
            )
            for index in range(34)
        ]
    )

    features = engine.build(
        MarketContext(
            snapshot=_snapshot(
                timestamp=started_at + timedelta(minutes=34),
                close=35.0,
            )
        )
    )

    assert features.technical_history_count == 34
    assert features.macd_signal == 7.0
    assert features.atr == 2.0


def test_feature_engine_builds_cpr_from_prior_session_only():
    engine = FeatureEngine()
    prior_day = datetime(2026, 6, 1, 9, 15)
    engine.build(MarketContext(snapshot=_snapshot(timestamp=prior_day, close=100, high=110, low=95)))
    prior_features = engine.build(
        MarketContext(
            snapshot=_snapshot(
                timestamp=prior_day + timedelta(hours=6),
                close=105,
                high=108,
                low=90,
            )
        )
    )

    current_features = engine.build(
        MarketContext(
            snapshot=_snapshot(
                timestamp=datetime(2026, 6, 2, 9, 15),
                close=106,
            )
        )
    )

    assert prior_features.cpr_pivot is None
    assert round(current_features.cpr_pivot or 0, 6) == 103.333333
    assert current_features.cpr_bottom_central == 102.5
    assert round(current_features.cpr_top_central or 0, 6) == 104.166667

    for index in range(220):
        current_features = engine.build(
            MarketContext(
                snapshot=_snapshot(
                    timestamp=datetime(2026, 6, 2, 9, 16) + timedelta(minutes=index),
                    close=106 + index,
                )
            )
        )

    assert current_features.technical_history_count == 200
    assert round(current_features.cpr_pivot or 0, 6) == 103.333333


def test_feature_engine_advances_history_only_on_completed_one_minute_candles():
    engine = FeatureEngine(candle_interval_seconds=60)
    started_at = datetime(2026, 6, 2, 9, 15)

    for seconds, close in ((0, 100.0), (5, 105.0), (55, 95.0)):
        features = engine.build(
            MarketContext(
                snapshot=_snapshot(
                    timestamp=started_at + timedelta(seconds=seconds),
                    close=close,
                )
            )
        )
        assert features.technical_history_count == 0

    completed = engine.build(
        MarketContext(
            snapshot=_snapshot(
                timestamp=started_at + timedelta(minutes=1),
                close=102.0,
            )
        )
    )

    assert completed.technical_history_count == 1
    candle = engine.technicals._snapshots["BANKNIFTY"][0]
    assert candle.open == 100.0
    assert candle.high == 105.0
    assert candle.low == 95.0
    assert candle.close == 95.0


def test_feature_engine_builds_completed_5m_and_15m_technical_histories():
    engine = FeatureEngine()
    started_at = datetime(2026, 6, 2, 9, 15)

    for index in range(526):
        features = engine.build(
            MarketContext(
                snapshot=_snapshot(
                    timestamp=started_at + timedelta(minutes=index),
                    close=float(index + 1),
                )
            )
        )

    assert features.technical_5m.history_count == 105
    assert features.technical_15m.history_count == 35
    assert features.technical_5m.supertrend_direction == "bullish"
    assert features.technical_15m.supertrend_direction == "bullish"
    assert features.technical_5m.price_vs_vwap_pct is None
    assert features.technical_15m.price_vs_vwap_pct is None


def test_feature_engine_exposes_5m_and_15m_vwap_distance():
    engine = FeatureEngine()
    started_at = datetime(2026, 6, 2, 9, 15)

    for index in range(16):
        features = engine.build(
            MarketContext(
                snapshot=_snapshot(
                    timestamp=started_at + timedelta(minutes=index),
                    close=100.0 + index,
                    volume=1000 + index * 10,
                    vwap=99.0 + index,
                )
            )
        )

    assert features.technical_5m.price_vs_vwap_pct is not None
    assert features.technical_15m.price_vs_vwap_pct is not None
    assert features.technical_5m.price_vs_vwap_pct > 0
    assert features.technical_15m.price_vs_vwap_pct > 0


def test_feature_engine_does_not_expose_timeframe_vwap_without_volume_delta():
    engine = FeatureEngine()
    started_at = datetime(2026, 6, 2, 9, 15)

    for index in range(16):
        features = engine.build(
            MarketContext(
                snapshot=_snapshot(
                    timestamp=started_at + timedelta(minutes=index),
                    close=100.0 + index,
                    volume=1000,
                    vwap=99.0 + index,
                )
            )
        )

    assert features.technical_5m.price_vs_vwap_pct is None
    assert features.technical_15m.price_vs_vwap_pct is None


def _snapshot(
    *,
    timestamp: datetime,
    close: float,
    high: float | None = None,
    low: float | None = None,
    volume: int = 1000,
    vwap: float | None = None,
) -> MarketSnapshot:
    return MarketSnapshot(
        symbol="BANKNIFTY",
        timestamp=timestamp,
        last_price=close,
        open=close,
        high=high if high is not None else close + 1,
        low=low if low is not None else close - 1,
        close=close,
        volume=volume,
        vwap=close if vwap is None else vwap,
    )
