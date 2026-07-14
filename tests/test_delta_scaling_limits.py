from trading_ai.delta_paper_runner import DeltaContinuousConfig
from trading_ai.execution_engine.position_risk import (
    PositionRiskConfig,
    PositionRiskGate,
)
from trading_ai.models import (
    Bias,
    RiskLevel,
    Strategy,
    TradeLeg,
    TradeRecommendation,
)


def _recommendation() -> TradeRecommendation:
    return TradeRecommendation(
        symbol="BTCUSD",
        strategy=Strategy.FUTURES_MOMENTUM,
        direction=Bias.BULLISH,
        legs=[TradeLeg(symbol="BTCUSD", side="BUY", quantity=1)],
        confidence=80,
        risk_level=RiskLevel.MODERATE,
        position_size=0.25,
        reasons=["fresh aligned decision"],
        agent_consensus={},
        execution_mode="PAPER_CRYPTO",
        approved=True,
    )


def test_delta_defaults_allow_one_entry_per_symbol_for_ma_strategy() -> None:
    config = DeltaContinuousConfig()

    assert config.strategy_mode == "unified"
    assert config.max_positions_per_symbol == 1
    assert config.max_open_positions == 2
    assert config.max_open_risk == 2000
    assert config.stop_loss == 1000
    assert config.target == 2000


def test_tenth_symbol_entry_is_allowed_and_eleventh_is_blocked() -> None:
    gate = PositionRiskGate(
        PositionRiskConfig(
            stop_loss=50,
            max_open_positions=20,
            max_positions_per_symbol=10,
            max_open_risk=1000,
        )
    )
    nine = [{"symbol": "BTCUSD"} for _ in range(9)]
    ten = [{"symbol": "BTCUSD"} for _ in range(10)]

    assert gate.evaluate(_recommendation(), nine).approved is True
    blocked = gate.evaluate(_recommendation(), ten)
    assert blocked.approved is False
    assert blocked.rejected_reasons[-1] == (
        "Position limit active: max_positions_per_symbol_BTCUSD_10"
    )
