from __future__ import annotations

from typing import Any

from trading_ai.execution_engine.delta_client import DeltaRestClient
from trading_ai.execution_engine.order_intent import OrderIntent, OrderIntentStore
from trading_ai.execution_engine.testnet_validation import record_testnet_lifecycle


FINAL_STATES = {"filled", "cancelled", "rejected"}


class DeltaExecutionAdapter:
    def __init__(
        self,
        client: DeltaRestClient,
        store: OrderIntentStore,
        *,
        live_guard=None,
        product_catalog=None,
        risk_evaluator=None,
        alerts=None,
        testnet_validation=None,
    ) -> None:
        self.client = client
        self.store = store
        self.live_guard = live_guard
        self.product_catalog = product_catalog
        self.risk_evaluator = risk_evaluator
        self.alerts = alerts
        self.testnet_validation = testnet_validation

    def submit(self, intent: OrderIntent) -> OrderIntent:
        if self.client.config.environment == "production":
            if self.live_guard is None:
                raise PermissionError("Production Delta execution requires a live trade guard.")
            self.live_guard.assert_can_trade(intent)
            if self.product_catalog is None:
                raise PermissionError("Production Delta execution requires verified product metadata.")
            if self.risk_evaluator is None:
                raise PermissionError("Production Delta execution requires an order risk evaluator.")
            risk = self.risk_evaluator(intent)
            if not risk.get("allowed", False):
                raise PermissionError("Production Delta order risk blocked: " + ", ".join(risk.get("failed_checks") or ["unknown risk failure"]))
        if self.product_catalog is not None:
            product = self.product_catalog.require_tradable(intent.product_id, intent.symbol, intent.size)
            self.product_catalog.validate_price(product, intent.limit_price)
            self.product_catalog.validate_price(product, intent.stop_price)
        existing = self.store.get(intent.client_order_id)
        if existing is not None:
            if existing.status in FINAL_STATES or existing.exchange_order_id:
                self._record_testnet("duplicate_prevention", True, {"client_order_id": intent.client_order_id, "status": existing.status})
                return existing
            if existing.status not in {"intended", "send_failed"}:
                self._record_testnet("duplicate_prevention", True, {"client_order_id": intent.client_order_id, "status": existing.status})
                return existing
            intent = existing
        else:
            self.store.append(intent)
        payload = {
            "product_id": intent.product_id,
            "size": intent.size,
            "side": intent.side,
            "order_type": intent.order_type,
            "reduce_only": intent.reduce_only,
            "client_order_id": intent.client_order_id,
        }
        if intent.limit_price is not None:
            payload["limit_price"] = intent.limit_price
        if intent.stop_price is not None:
            payload["stop_price"] = intent.stop_price
        if intent.order_type == "limit_order":
            payload["time_in_force"] = intent.time_in_force
            payload["post_only"] = intent.post_only
        try:
            response = self.client.place_order(payload)
        except Exception as exc:
            if self.alerts is not None:
                self.alerts.emit("order_send_failed", str(exc), severity="critical", context={"client_order_id": intent.client_order_id})
            self._record_testnet("network_failure", True, {"client_order_id": intent.client_order_id, "error": str(exc)})
            return self.store.transition(intent, "send_failed", error=str(exc))
        result = response.get("result") or response
        state = str(result.get("state") or result.get("status") or "sent").lower()
        status = "rejected" if state in {"rejected", "failed"} else state
        if status == "rejected" and self.alerts is not None:
            self.alerts.emit("order_rejected", str(result.get("reason") or "Delta rejected order"), severity="critical", context={"client_order_id": intent.client_order_id})
        filled_size = (
            max(0, intent.size - int(result["unfilled_size"]))
            if result.get("unfilled_size") is not None
            else int(result.get("filled_size", 0))
        )
        updated = self.store.transition(
            intent,
            status,
            exchange_order_id=str(result.get("id")) if result.get("id") is not None else None,
            filled_size=filled_size,
            error=str(result.get("reason") or "") or None,
            response=response,
        )
        if status == "rejected":
            self._record_testnet("rejection", True, {"client_order_id": intent.client_order_id, "reason": updated.error})
        else:
            self._record_testnet("place_order", True, {"client_order_id": intent.client_order_id, "exchange_order_id": updated.exchange_order_id, "status": updated.status})
        if 0 < filled_size < intent.size:
            self._record_testnet("partial_fill", True, {"client_order_id": intent.client_order_id, "filled_size": filled_size, "size": intent.size})
        return updated

    def cancel(self, client_order_id: str) -> OrderIntent:
        intent = self.store.get(client_order_id)
        if intent is None or not intent.exchange_order_id:
            raise ValueError(f"Sent order intent not found: {client_order_id}.")
        if intent.status in FINAL_STATES:
            return intent
        try:
            response = self.client.cancel_order(intent.exchange_order_id, intent.product_id)
        except Exception as exc:
            if self.alerts is not None:
                self.alerts.emit("cancel_failed", str(exc), severity="critical", context={"client_order_id": intent.client_order_id})
            return self.store.transition(intent, "cancel_failed", error=str(exc))
        updated = self.store.transition(intent, "cancelled", response=response, error=None)
        self._record_testnet("cancel_order", True, {"client_order_id": intent.client_order_id, "exchange_order_id": intent.exchange_order_id})
        return updated

    def _record_testnet(self, check: str, passed: bool, evidence: dict[str, Any]) -> None:
        if self.client.config.environment != "testnet":
            return
        record_testnet_lifecycle(self.testnet_validation, check, passed=passed, evidence=evidence)
