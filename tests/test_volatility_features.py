from datetime import datetime, timedelta

from trading_ai.data_engine.feature_engine import FeatureEngine
from trading_ai.models import MarketContext, MarketSnapshot, OptionChainSnapshot


def test_feature_engine_builds_realized_volatility_and_iv_percentile_history():
    engine = FeatureEngine()
    started_at = datetime(2026, 6, 2, 9, 15)
    features = None
    close = 100.0
    for index in range(22):
        features = engine.build(
            MarketContext(
                snapshot=_snapshot(
                    timestamp=started_at + timedelta(minutes=index),
                    close=close,
                ),
                option_chain=_chain(iv=10.0 + index),
            )
        )
        close *= 1.01

    assert features is not None
    assert features.volatility_history_count == 21
    assert round(features.realized_volatility_pct or 0, 10) == 0
    assert features.iv_history_count == 21
    assert features.iv_percentile == 100.0

    replaced = engine.build(
        MarketContext(
            snapshot=_snapshot(
                timestamp=started_at + timedelta(minutes=21),
                close=close,
            ),
            option_chain=_chain(iv=5.0),
        )
    )

    assert replaced.volatility_history_count == 21
    assert replaced.iv_history_count == 21
    assert replaced.iv_percentile == 100.0


def _snapshot(*, timestamp: datetime, close: float) -> MarketSnapshot:
    return MarketSnapshot(
        symbol="BANKNIFTY",
        timestamp=timestamp,
        last_price=close,
        open=close,
        high=close + 1,
        low=close - 1,
        close=close,
        volume=1000,
        vwap=close,
    )


def _chain(*, iv: float) -> OptionChainSnapshot:
    return OptionChainSnapshot(
        underlying="BANKNIFTY",
        expiry="30Jun2026",
        spot_price=55620,
        pcr=1.2,
        max_pain=55600,
        call_iv={55600.0: iv},
        put_iv={55600.0: iv},
    )
