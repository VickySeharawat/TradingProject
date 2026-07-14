from __future__ import annotations

from trading_ai.execution_engine.delta_risk import DeltaRiskInput, evaluate_delta_order_risk, size_for_max_loss


def risk_input(**changes):
    values = dict(
        symbol="BTCUSD",
        side="buy",
        mark_price=100,
        size=2,
        contract_value=0.01,
        leverage=2,
        available_balance_inr=1000,
        account_equity_inr=5000,
        current_margin_inr=500,
        liquidation_price=80,
        stop_price=95,
        spread_pct=0.05,
        estimated_slippage_pct=0.02,
        fee_rate_pct=0.05,
    )
    values.update(changes)
    return DeltaRiskInput(**values)


def test_delta_risk_preview_includes_margin_cost_and_liquidation_buffer() -> None:
    report = evaluate_delta_order_risk(risk_input(), {
        "max_position_value": 1000,
        "max_loss_per_trade": 100,
        "max_leverage": 3,
        "max_margin_usage_pct": 50,
        "max_spread_pct": 0.2,
        "max_slippage_pct": 0.1,
        "min_liquidation_buffer_pct": 10,
    })

    assert report["allowed"] is True
    assert report["notional_inr_preview"] == 170
    assert report["liquidation_buffer_pct"] == 20


def test_delta_risk_blocks_margin_leverage_liquidation_and_execution_quality() -> None:
    report = evaluate_delta_order_risk(
        risk_input(leverage=10, available_balance_inr=1, liquidation_price=None, spread_pct=1, estimated_slippage_pct=1),
        {"max_leverage": 3, "max_margin_usage_pct": 10, "max_spread_pct": 0.2, "max_slippage_pct": 0.1, "min_liquidation_buffer_pct": 10},
    )

    assert report["allowed"] is False
    assert {"available_balance", "leverage", "spread", "slippage", "liquidation_buffer"}.issubset(report["failed_checks"])


def test_risk_based_size_is_bounded_by_exchange_maximum() -> None:
    assert size_for_max_loss(max_loss_inr=100, mark_price=100, stop_price=95, contract_value=0.01, usdinr=85, maximum_size=10) == 10
