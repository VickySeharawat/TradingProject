from datetime import datetime

from trading_ai.data_engine.feature_engine import FeatureEngine
from trading_ai.data_engine.implied_volatility import OptionImpliedVolatilityCalculator
from trading_ai.models import MarketContext, MarketSnapshot, OptionChainSnapshot


def test_black_76_solver_recovers_known_volatility():
    calculator = OptionImpliedVolatilityCalculator(risk_free_rate=0)
    premium = calculator._price(100, 100, 0.2, 1, 1, True)

    iv = calculator.solve(
        spot=100,
        strike=100,
        premium=premium,
        time_to_expiry=1,
        is_call=True,
    )

    assert iv is not None
    assert round(iv, 6) == 0.2


def test_feature_engine_calculates_missing_iv_from_midpoint_and_ltp():
    context = MarketContext(
        snapshot=MarketSnapshot(
            symbol="BANKNIFTY",
            timestamp=datetime(2026, 1, 1, 9, 15),
            last_price=100,
            open=100,
            high=101,
            low=99,
            close=100,
            volume=0,
            vwap=100,
        ),
        option_chain=OptionChainSnapshot(
            underlying="BANKNIFTY",
            expiry="01Jan2027",
            spot_price=100,
            pcr=1,
            max_pain=100,
            call_oi={100.0: 100},
            put_oi={100.0: 100},
            call_best_bid={100.0: 7.9},
            call_best_ask={100.0: 8.1},
            put_ltp={100.0: 8.0},
        ),
    )

    features = FeatureEngine(risk_free_rate=0).build(context)

    assert features.option_iv_available is True
    assert 19 < features.iv < 21
    assert 19 < features.atm_call_iv < 21
    assert 19 < features.atm_put_iv < 21
    assert features.atm_option_greeks is not None
    assert features.gamma_exposure_proxy_available is True


def test_invalid_option_premium_is_not_converted_to_iv():
    calculator = OptionImpliedVolatilityCalculator(risk_free_rate=0)

    assert calculator.solve(
        spot=100,
        strike=100,
        premium=100,
        time_to_expiry=1,
        is_call=True,
    ) is None
