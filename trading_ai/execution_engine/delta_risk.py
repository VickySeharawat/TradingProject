from __future__ import annotations

from dataclasses import asdict, dataclass
import math
from typing import Any


@dataclass(frozen=True)
class DeltaRiskInput:
    symbol: str
    side: str
    mark_price: float
    size: int
    contract_value: float
    leverage: float
    available_balance_inr: float
    account_equity_inr: float
    current_margin_inr: float
    liquidation_price: float | None
    stop_price: float
    spread_pct: float
    estimated_slippage_pct: float
    fee_rate_pct: float
    funding_rate_pct: float = 0.0
    usdinr: float = 85.0


def evaluate_delta_order_risk(
    value: DeltaRiskInput,
    policy: dict[str, Any],
) -> dict[str, Any]:
    if value.mark_price <= 0 or value.contract_value <= 0 or value.size <= 0 or value.leverage <= 0:
        raise ValueError("Delta risk input requires positive price, contract value, size, and leverage.")
    quote_notional = value.mark_price * value.contract_value * value.size
    notional_inr = quote_notional * value.usdinr
    required_margin_inr = notional_inr / value.leverage
    projected_margin_pct = (
        (value.current_margin_inr + required_margin_inr) / value.account_equity_inr * 100.0
        if value.account_equity_inr > 0
        else math.inf
    )
    stop_distance = abs(value.mark_price - value.stop_price)
    stop_loss_inr = stop_distance * value.contract_value * value.size * value.usdinr
    estimated_cost_inr = notional_inr * (
        value.fee_rate_pct * 2.0
        + value.estimated_slippage_pct
        + abs(value.funding_rate_pct)
    ) / 100.0
    max_loss_inr = stop_loss_inr + estimated_cost_inr
    liquidation_buffer_pct = (
        abs(value.mark_price - value.liquidation_price) / value.mark_price * 100.0
        if value.liquidation_price is not None
        else None
    )
    checks = {
        "position_value": notional_inr <= float(policy.get("max_position_value", math.inf)),
        "loss_per_trade": max_loss_inr <= float(policy.get("max_loss_per_trade", math.inf)),
        "available_balance": required_margin_inr <= value.available_balance_inr,
        "leverage": value.leverage <= float(policy.get("max_leverage", math.inf)),
        "margin_usage": projected_margin_pct <= float(policy.get("max_margin_usage_pct", math.inf)),
        "spread": value.spread_pct <= float(policy.get("max_spread_pct", math.inf)),
        "slippage": value.estimated_slippage_pct <= float(policy.get("max_slippage_pct", math.inf)),
        "liquidation_buffer": liquidation_buffer_pct is not None and liquidation_buffer_pct >= float(policy.get("min_liquidation_buffer_pct", 0.0)),
    }
    failed = [name for name, passed in checks.items() if not passed]
    return {
        "allowed": not failed,
        "checks": checks,
        "failed_checks": failed,
        "quote_notional": round(quote_notional, 8),
        "notional_inr_preview": round(notional_inr, 2),
        "required_margin_inr_preview": round(required_margin_inr, 2),
        "projected_margin_usage_pct": round(projected_margin_pct, 4),
        "stop_loss_inr_preview": round(stop_loss_inr, 2),
        "estimated_cost_inr_preview": round(estimated_cost_inr, 2),
        "max_loss_inr_preview": round(max_loss_inr, 2),
        "liquidation_buffer_pct": round(liquidation_buffer_pct, 4) if liquidation_buffer_pct is not None else None,
        "input": asdict(value),
    }


def size_for_max_loss(
    *,
    max_loss_inr: float,
    mark_price: float,
    stop_price: float,
    contract_value: float,
    usdinr: float,
    maximum_size: int,
) -> int:
    risk_per_contract = abs(mark_price - stop_price) * contract_value * usdinr
    if risk_per_contract <= 0 or max_loss_inr <= 0:
        return 0
    return max(0, min(int(max_loss_inr // risk_per_contract), int(maximum_size)))
