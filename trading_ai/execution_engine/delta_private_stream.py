from __future__ import annotations

from typing import Any

from trading_ai.execution_engine.order_intent import OrderIntentStore
from trading_ai.execution_engine.testnet_validation import record_testnet_lifecycle


class DeltaPrivateOrderStream:
    """Applies authenticated order updates; WebSocket lifecycle is injected externally."""

    def __init__(self, store: OrderIntentStore, *, testnet_validation=None) -> None:
        self.store = store
        self.testnet_validation = testnet_validation

    def handle_message(self, payload: dict[str, Any]) -> dict[str, Any] | None:
        row = payload.get("result") if isinstance(payload.get("result"), dict) else payload
        client_order_id = str(row.get("client_order_id") or "")
        if not client_order_id:
            return None
        intent = self.store.get(client_order_id)
        if intent is None:
            return None
        status = str(row.get("state") or row.get("status") or intent.status).lower()
        unfilled = int(row.get("unfilled_size", max(intent.size - intent.filled_size, 0)))
        updated = self.store.transition(
            intent,
            status,
            exchange_order_id=str(row.get("id") or intent.exchange_order_id or "") or None,
            filled_size=max(0, intent.size - unfilled),
            response=payload,
        )
        if 0 < updated.filled_size < intent.size:
            record_testnet_lifecycle(
                self.testnet_validation,
                "partial_fill",
                passed=True,
                evidence={"client_order_id": client_order_id, "filled_size": updated.filled_size, "size": intent.size},
            )
        return updated.to_dict()
