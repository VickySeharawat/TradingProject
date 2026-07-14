from __future__ import annotations

from dataclasses import asdict, dataclass
import json
from pathlib import Path
from typing import Any

from trading_ai.config import live_trading_enabled


@dataclass(frozen=True)
class LiveGuardContext:
    strategy_status: str
    auto_trade_enabled: bool
    api_trade_permission: bool
    api_withdrawal_permission: bool
    ip_whitelisted: bool
    promotion_passed: bool
    websocket_healthy: bool
    rest_healthy: bool
    reconciliation_clean: bool
    data_fresh: bool
    daily_loss: float
    max_daily_loss: float
    open_risk: float
    max_open_risk: float
    margin_usage_pct: float
    max_margin_usage_pct: float
    leverage: float
    max_leverage: float
    duplicate_order: bool = False


class KillSwitchStore:
    def __init__(self, file_path: str = "data/delta_live_kill_switch.json") -> None:
        self.file_path = Path(file_path)

    def engaged(self) -> bool:
        # A missing kill-switch state is an unknown safety state. Live execution
        # must remain blocked until an operator explicitly disarms the switch.
        if not self.file_path.exists():
            return True
        try:
            return bool(json.loads(self.file_path.read_text(encoding="utf-8-sig")).get("engaged", True))
        except (json.JSONDecodeError, OSError):
            return True

    def set(self, engaged: bool, *, reason: str = "operator") -> dict[str, Any]:
        payload = {"engaged": bool(engaged), "reason": reason}
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        self.file_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        return payload


class LiveTradeGuard:
    def __init__(self, context_provider, kill_switch: KillSwitchStore) -> None:
        self.context_provider = context_provider
        self.kill_switch = kill_switch

    def evaluate(self) -> dict[str, Any]:
        context: LiveGuardContext = self.context_provider()
        checks = {
            "global_live_switch": live_trading_enabled(),
            "strategy_live_enabled": context.strategy_status == "live_enabled",
            "operator_auto_trade": context.auto_trade_enabled,
            "api_trade_permission": context.api_trade_permission,
            "api_withdrawal_disabled": not context.api_withdrawal_permission,
            "ip_whitelisted": context.ip_whitelisted,
            "promotion_passed": context.promotion_passed,
            "websocket_healthy": context.websocket_healthy,
            "rest_healthy": context.rest_healthy,
            "reconciliation_clean": context.reconciliation_clean,
            "data_fresh": context.data_fresh,
            "daily_loss_limit": context.daily_loss < context.max_daily_loss,
            "open_risk_limit": context.open_risk <= context.max_open_risk,
            "margin_limit": context.margin_usage_pct <= context.max_margin_usage_pct,
            "leverage_limit": context.leverage <= context.max_leverage,
            "no_duplicate_order": not context.duplicate_order,
            "kill_switch_off": not self.kill_switch.engaged(),
        }
        failed = [name for name, passed in checks.items() if not passed]
        return {
            "allowed": not failed,
            "checks": checks,
            "failed_checks": failed,
            "context": asdict(context),
        }

    def assert_can_trade(self, _intent=None) -> None:
        result = self.evaluate()
        if not result["allowed"]:
            raise PermissionError("Live trade blocked: " + ", ".join(result["failed_checks"]))

    def emergency_stop(self, adapter) -> dict[str, Any]:
        self.kill_switch.set(True, reason="emergency_stop")
        cancelled: list[str] = []
        errors: list[str] = []
        for intent in adapter.store.latest().values():
            if intent.status in {"filled", "cancelled", "rejected"} or not intent.exchange_order_id:
                continue
            try:
                adapter.cancel(intent.client_order_id)
                cancelled.append(intent.client_order_id)
            except Exception as exc:
                errors.append(f"{intent.client_order_id}: {exc}")
        return {"engaged": True, "cancelled": cancelled, "errors": errors}
