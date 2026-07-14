from datetime import datetime

from trading_ai.agents.advisory import GreeksAvailabilityAgent
from trading_ai.data_engine.feature_engine import FeatureEngine
from trading_ai.models import MarketContext, MarketSnapshot, OptionChainSnapshot


def test_feature_engine_calculates_nearest_strike_greeks_from_iv_maps():
    context = MarketContext(
        snapshot=MarketSnapshot(
            symbol="BANKNIFTY",
            timestamp=datetime(2026, 1, 1, 9, 15),
            last_price=100,
            open=100,
            high=100,
            low=100,
            close=100,
            volume=1000,
            vwap=100,
        ),
        option_chain=OptionChainSnapshot(
            underlying="BANKNIFTY",
            expiry="01Jan2027",
            spot_price=100,
            pcr=1,
            max_pain=100,
            call_iv={100.0: 20},
            put_iv={100.0: 20},
        ),
    )

    features = FeatureEngine(risk_free_rate=0).build(context)
    advisory = GreeksAvailabilityAgent().analyze(context, features)

    assert features.atm_option_greeks is not None
    assert features.atm_option_greeks.strike == 100
    assert round(features.atm_option_greeks.call.delta, 4) == 0.5398
    assert round(features.atm_option_greeks.put.delta, 4) == -0.4602
    assert round(features.atm_option_greeks.call.gamma, 5) == 0.01985
    assert round(features.atm_option_greeks.call.vega, 5) == 0.39695
    assert advisory.opinion == "atm_greeks_available"
    assert advisory.data_status == "complete"
    assert advisory.influenced_decision is False
