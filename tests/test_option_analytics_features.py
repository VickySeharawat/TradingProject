from datetime import datetime

from trading_ai.data_engine.feature_engine import FeatureEngine
from trading_ai.models import MarketContext, MarketSnapshot, OptionChainSnapshot


def test_feature_engine_builds_option_iv_average_and_nearest_strike_skew():
    context = MarketContext(
        snapshot=MarketSnapshot(
            symbol="BANKNIFTY",
            timestamp=datetime(2026, 6, 2, 9, 15),
            last_price=55620,
            open=55600,
            high=55650,
            low=55590,
            close=55620,
            volume=1000,
            vwap=55610,
        ),
        option_chain=OptionChainSnapshot(
            underlying="BANKNIFTY",
            expiry="30Jun2026",
            spot_price=55620,
            pcr=1.2,
            max_pain=55600,
            call_iv={55600.0: 18.0, 55800.0: 19.0},
            put_iv={55400.0: 19.5, 55600.0: 20.0},
        ),
    )

    features = FeatureEngine().build(context)

    assert features.option_iv_available is True
    assert features.average_call_iv == 18.5
    assert features.average_put_iv == 19.75
    assert features.atm_call_iv == 18.0
    assert features.atm_put_iv == 20.0
    assert features.put_call_iv_skew == 2.0


def test_feature_engine_leaves_option_iv_features_empty_without_iv_maps():
    context = MarketContext(
        snapshot=MarketSnapshot(
            symbol="BANKNIFTY",
            timestamp=datetime(2026, 6, 2, 9, 15),
            last_price=55620,
            open=55600,
            high=55650,
            low=55590,
            close=55620,
            volume=1000,
            vwap=55610,
        ),
        option_chain=OptionChainSnapshot(
            underlying="BANKNIFTY",
            expiry="30Jun2026",
            spot_price=55620,
            pcr=1.2,
            max_pain=55600,
        ),
    )

    features = FeatureEngine().build(context)

    assert features.option_iv_available is False
    assert features.put_call_iv_skew is None


def test_feature_engine_builds_explicit_gamma_oi_proxy_without_dealer_assumptions():
    context = MarketContext(
        snapshot=MarketSnapshot(
            symbol="BANKNIFTY",
            timestamp=datetime(2026, 1, 1, 9, 15),
            last_price=100,
            open=100,
            high=101,
            low=99,
            close=100,
            volume=1000,
            vwap=100,
        ),
        option_chain=OptionChainSnapshot(
            underlying="BANKNIFTY",
            expiry="01Jan2027",
            spot_price=100,
            pcr=2,
            max_pain=100,
            call_oi={100.0: 100},
            put_oi={100.0: 200},
            call_iv={100.0: 20},
            put_iv={100.0: 20},
        ),
    )

    features = FeatureEngine(risk_free_rate=0).build(context)

    assert features.gamma_exposure_proxy_available is True
    assert features.call_gamma_oi_proxy is not None
    assert features.put_gamma_oi_proxy == features.call_gamma_oi_proxy * 2
    assert features.net_gamma_oi_proxy == -features.call_gamma_oi_proxy
