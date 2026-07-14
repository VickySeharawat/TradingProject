from trading_ai.execution_engine.position_risk import PositionRiskConfig, PositionRiskGate
from trading_ai.execution_engine.positions import PaperPositionStore
from trading_ai.models import (
    Bias,
    PaperExecutionResult,
    RiskLevel,
    Strategy,
    TradeLeg,
    TradeRecommendation,
)


def _recommendation(price: float, *, action: str) -> TradeRecommendation:
    return TradeRecommendation(
        symbol="TEST",
        strategy=Strategy.MA_TREND_PULLBACK,
        direction=Bias.BULLISH,
        legs=[TradeLeg(symbol="TEST", side="BUY", quantity=1, entry_price=price)],
        confidence=80,
        risk_level=RiskLevel.MODERATE,
        position_size=1,
        reasons=[],
        agent_consensus={},
        approved=True,
        position_action=action,
        entry_technical_history_count=42,
    )


def _result(price: float, *, action: str, journal_id: str) -> PaperExecutionResult:
    return PaperExecutionResult(
        status="PAPER_ORDER_CREATED",
        recommendation=_recommendation(price, action=action),
        message="paper",
        journal_id=journal_id,
    )


def test_average_reentry_merges_quantity_and_weighted_entry(tmp_path):
    store = PaperPositionStore(str(tmp_path / "positions.json"))
    opened = store.open_from_execution(_result(100, action="OPEN", journal_id="j1"))
    averaged = store.open_from_execution(
        _result(90, action="AVERAGE", journal_id="j2")
    )

    assert opened is not None
    assert averaged is not None
    assert averaged.position_id == opened.position_id
    assert averaged.entry_count == 2
    assert averaged.legs[0].quantity == 2
    assert averaged.legs[0].entry_price == 95
    assert averaged.average_entry_journal_ids == ["j2"]
    assert averaged.entry_technical_history_count == 42
    assert len(store.open_positions()) == 1


def test_position_gate_allows_one_same_direction_average_then_blocks_next():
    gate = PositionRiskGate(
        PositionRiskConfig(
            stop_loss=1000,
            max_open_positions=1,
            max_positions_per_symbol=1,
            max_open_risk=1000,
        )
    )
    open_position = {
        "symbol": "TEST",
        "strategy": Strategy.MA_TREND_PULLBACK.value,
        "direction": Bias.BULLISH.value,
        "entry_count": 1,
    }

    allowed = gate.evaluate(
        _recommendation(90, action="AVERAGE"),
        [open_position],
    )
    blocked = gate.evaluate(
        _recommendation(85, action="AVERAGE"),
        [{**open_position, "entry_count": 2}],
    )

    assert allowed.approved is True
    assert blocked.approved is False
    assert blocked.rejected_reasons == [
        "Average re-entry limit active: max_average_reentries_1"
    ]
