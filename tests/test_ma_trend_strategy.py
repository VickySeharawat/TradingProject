from datetime import datetime

from trading_ai.ma_trend_strategy import MaTrendPullbackStrategy
from trading_ai.models import Bias, FeatureSet, MarketContext, MarketSnapshot, Strategy


def _context(*, price=110, low=109, high=111) -> MarketContext:
    return MarketContext(
        snapshot=MarketSnapshot(
            symbol="TEST",
            timestamp=datetime(2026, 6, 10, 11),
            last_price=price,
            open=price,
            high=high,
            low=low,
            close=price,
            volume=1,
            vwap=price,
        )
    )


def _features(**overrides) -> FeatureSet:
    values = {
        "symbol": "TEST",
        "price_vs_vwap_pct": 0,
        "intraday_range_pct": 0,
        "momentum_pct": 0,
        "pcr": 0,
        "iv": 0,
        "india_vix": 0,
        "regime_hint": "test",
        "technical_history_count": 50,
        "previous_close": 109,
        "ema_9": 108,
        "ema_21": 106,
        "ema_44": 104,
        "rsi": 41,
        "previous_rsi": 39,
        "macd": 2,
        "macd_signal": 1,
        "previous_macd": 0,
        "previous_macd_signal": 1,
    }
    values.update(overrides)
    return FeatureSet(**values)


def test_buys_on_bullish_alignment_macd_cross_and_rsi_recovery():
    recommendation = MaTrendPullbackStrategy().recommend(_features(), _context())

    assert recommendation.strategy == Strategy.MA_TREND_PULLBACK
    assert recommendation.direction == Bias.BULLISH
    assert recommendation.legs[0].side == "BUY"


def test_sells_on_bearish_alignment_macd_cross_and_rsi_reversal():
    recommendation = MaTrendPullbackStrategy().recommend(
        _features(
            ema_9=102,
            ema_21=104,
            ema_44=106,
            rsi=59,
            previous_rsi=61,
            macd=-2,
            macd_signal=-1,
            previous_macd=0,
            previous_macd_signal=-1,
        ),
        _context(price=100, low=99, high=101),
    )

    assert recommendation.direction == Bias.BEARISH
    assert recommendation.legs[0].side == "SELL"


def test_reenters_after_ema44_touch_in_bullish_trend():
    recommendation = MaTrendPullbackStrategy().recommend(
        _features(
            rsi=55,
            previous_rsi=54,
            macd=2,
            macd_signal=1,
            previous_macd=1,
            previous_macd_signal=0,
            previous_close=103.5,
        ),
        _context(price=110),
    )

    assert recommendation.direction == Bias.BULLISH
    assert "EMA 44" in recommendation.reasons[-1]
    assert recommendation.position_action == "AVERAGE"


def test_advisory_state_is_not_required_for_strategy_decision():
    recommendation = MaTrendPullbackStrategy().recommend(_features(), _context())

    assert recommendation.legs
    assert recommendation.agent_consensus == {
        "ma_trend_pullback_strategy": "bullish"
    }
