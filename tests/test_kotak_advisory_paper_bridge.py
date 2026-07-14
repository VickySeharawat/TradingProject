from trading_ai.models import (
    AdvisorySignal,
    Bias,
    FeatureSet,
    MarketContext,
    MarketSnapshot,
    OptionChainSnapshot,
    RiskLevel,
    Strategy,
    TradeRecommendation,
)
from datetime import datetime
from trading_ai.watchlist import PaperDecisionPipeline


def _features(**overrides) -> FeatureSet:
    values = {
        "symbol": "BANKNIFTY",
        "price_vs_vwap_pct": -0.2,
        "intraday_range_pct": 0.8,
        "momentum_pct": -0.5,
        "pcr": 0.95,
        "iv": 0.0,
        "india_vix": 0.0,
        "regime_hint": "live_kotak",
        "technical_history_count": 35,
        "crypto_context_available": False,
    }
    values.update(overrides)
    return FeatureSet(**values)


def _current_rejected() -> TradeRecommendation:
    return TradeRecommendation(
        symbol="BANKNIFTY",
        strategy=Strategy.WATCHLIST,
        direction=Bias.NEUTRAL,
        legs=[],
        confidence=66.5,
        risk_level=RiskLevel.MODERATE,
        position_size=0.0,
        reasons=["MVP path stayed neutral."],
        agent_consensus={"trend_agent": "neutral"},
        approved=False,
        rejected_reasons=["No executable paper legs were generated."],
    )


def _signals(**opinions) -> list[AdvisorySignal]:
    defaults = {
        "advisory_collaboration_bus": ("collaboration", "bearish_consensus", 90),
        "meta_strategy_advisory_agent": ("strategy", "futures_bearish_momentum_watch", 90),
        "technical_trend_advisory_agent": ("trend", "technical_trend_bearish", 80),
        "market_regime_advisory_agent": ("regime", "bearish_trend_regime", 80),
        "advisory_confidence_agent": ("confidence", "high_advisory_confidence", 82),
        "advisory_risk_capital_agent": ("risk", "risk_reduced", 75),
    }
    defaults.update(opinions)
    return [
        AdvisorySignal(name, category, opinion, confidence, "complete", False)
        for name, (category, opinion, confidence) in defaults.items()
    ]


def test_kotak_advisory_bridge_creates_strict_paper_futures_candidate():
    candidate = PaperDecisionPipeline._build_advisory_paper_candidate(
        _features(),
        _signals(),
        _current_rejected(),
    )

    assert candidate is not None
    assert candidate.strategy == Strategy.FUTURES_MOMENTUM
    assert candidate.direction == Bias.BEARISH
    assert candidate.legs[0].symbol == "BANKNIFTY FUT"
    assert candidate.legs[0].side == "SELL"
    assert candidate.approved is False
    assert "Live broker order placement remains disabled." in candidate.reasons


def test_kotak_advisory_bridge_blocks_directional_contradiction():
    candidate = PaperDecisionPipeline._build_advisory_paper_candidate(
        _features(),
        _signals(
            advisory_collaboration_bus=(
                "collaboration",
                "directional_contradiction",
                10,
            )
        ),
        _current_rejected(),
    )

    assert candidate is None


def _option_context() -> MarketContext:
    return MarketContext(
        snapshot=MarketSnapshot(
            symbol="BANKNIFTY",
            timestamp=datetime(2026, 6, 10, 11),
            last_price=55400,
            open=55300,
            high=55500,
            low=55200,
            close=55400,
            volume=1,
            vwap=55350,
        ),
        option_chain=OptionChainSnapshot(
            underlying="BANKNIFTY",
            expiry="30Jun2026",
            spot_price=55400,
            pcr=1.1,
            max_pain=55300,
            call_oi={55500.0: 1000, 55600.0: 2000, 55700.0: 500},
            put_oi={55300.0: 1000, 55200.0: 2000, 55100.0: 500},
            call_ltp={55500.0: 180, 55600.0: 130, 55700.0: 90},
            put_ltp={55300.0: 170, 55200.0: 120, 55100.0: 80},
        ),
    )


def test_kotak_advisory_bridge_creates_bull_put_spread_for_mixed_regime():
    candidate = PaperDecisionPipeline._build_advisory_paper_candidate(
        _features(
            market_breadth_available=True,
            breadth_coverage_pct=100,
        ),
        _signals(
            advisory_collaboration_bus=("collaboration", "bullish_consensus", 90),
            meta_strategy_advisory_agent=("strategy", "index_bullish_setup_watch", 90),
            technical_trend_advisory_agent=("trend", "technical_trend_mixed", 60),
            market_regime_advisory_agent=("regime", "mixed_regime", 60),
            advisory_confidence_agent=("confidence", "moderate_advisory_confidence", 72),
        ),
        _current_rejected(),
        _option_context(),
    )

    assert candidate is not None
    assert candidate.strategy == Strategy.BULL_PUT_SPREAD
    assert [(leg.side, leg.symbol) for leg in candidate.legs] == [
        ("SELL", "BANKNIFTY 55200 PE"),
        ("BUY", "BANKNIFTY 55100 PE"),
    ]
    assert all(leg.entry_price is not None for leg in candidate.legs)


def test_kotak_advisory_bridge_creates_bear_call_spread_for_mixed_regime():
    candidate = PaperDecisionPipeline._build_advisory_paper_candidate(
        _features(),
        _signals(
            meta_strategy_advisory_agent=("strategy", "index_bearish_setup_watch", 90),
            technical_trend_advisory_agent=("trend", "technical_trend_mixed", 60),
            market_regime_advisory_agent=("regime", "mixed_regime", 60),
            advisory_confidence_agent=("confidence", "moderate_advisory_confidence", 72),
        ),
        _current_rejected(),
        _option_context(),
    )

    assert candidate is not None
    assert candidate.strategy == Strategy.BEAR_CALL_SPREAD
    assert [(leg.side, leg.symbol) for leg in candidate.legs] == [
        ("SELL", "BANKNIFTY 55600 CE"),
        ("BUY", "BANKNIFTY 55700 CE"),
    ]
