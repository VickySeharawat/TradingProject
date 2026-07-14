from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class OrderIntent:
    client_order_id: str
    strategy_id: str
    signal_id: str
    symbol: str
    product_id: int
    side: str
    size: int
    order_type: str = "market_order"
    limit_price: float | None = None
    stop_price: float | None = None
    time_in_force: str = "gtc"
    post_only: bool = False
    reduce_only: bool = False
    status: str = "intended"
    exchange_order_id: str | None = None
    filled_size: int = 0
    error: str | None = None
    response: dict[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    updated_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def make_client_order_id(strategy_id: str, symbol: str, signal_id: str, side: str) -> str:
    digest = hashlib.sha256(f"{strategy_id}|{symbol}|{signal_id}|{side}".encode()).hexdigest()[:12]
    prefix = "sb1"
    compact_symbol = "".join(char for char in symbol if char.isalnum())[:8]
    return f"{prefix}-{compact_symbol}-{side[:1].lower()}-{digest}"[:32]


class OrderIntentStore:
    def __init__(self, file_path: str = "data/delta_order_intents.jsonl") -> None:
        self.file_path = Path(file_path)

    def append(self, intent: OrderIntent) -> OrderIntent:
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        with self.file_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(intent.to_dict(), sort_keys=True) + "\n")
        return intent

    def latest(self) -> dict[str, OrderIntent]:
        if not self.file_path.exists():
            return {}
        result: dict[str, OrderIntent] = {}
        for line in self.file_path.read_text(encoding="utf-8-sig").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            result[str(row["client_order_id"])] = OrderIntent(**row)
        return result

    def get(self, client_order_id: str) -> OrderIntent | None:
        return self.latest().get(client_order_id)

    def transition(self, intent: OrderIntent, status: str, **changes: Any) -> OrderIntent:
        updated = replace(
            intent,
            status=status,
            updated_at=datetime.now(timezone.utc).isoformat(),
            **changes,
        )
        return self.append(updated)


def build_order_intent(
    definition: dict[str, Any],
    *,
    signal_id: str,
    symbol: str,
    product_id: int,
    direction: str,
    size: int,
    planned_price: float | None = None,
    reduce_only: bool = False,
) -> OrderIntent:
    if direction not in {"bullish", "bearish"}:
        raise ValueError("Order intent requires bullish or bearish direction.")
    if int(size) <= 0:
        raise ValueError("Order intent size must be positive.")
    entry = definition.get("entry_action") or {}
    configured_mode = str(entry.get("order_type") or entry.get("mode") or "market")
    order_type = "limit_order" if configured_mode in {"limit", "limit_order", "limit_at_liquidity"} else "market_order"
    if order_type == "limit_order" and planned_price is None:
        raise ValueError("Limit order intent requires a planned price.")
    side = "buy" if direction == "bullish" else "sell"
    strategy_id = str(definition.get("id") or "")
    return OrderIntent(
        client_order_id=make_client_order_id(strategy_id, symbol, signal_id, side),
        strategy_id=strategy_id,
        signal_id=signal_id,
        symbol=symbol,
        product_id=int(product_id),
        side=side,
        size=int(size),
        order_type=order_type,
        limit_price=planned_price if order_type == "limit_order" else None,
        time_in_force=str(entry.get("time_in_force") or "gtc"),
        post_only=bool(entry.get("post_only", False)),
        reduce_only=bool(reduce_only),
    )


def build_exit_order_intent(
    definition: dict[str, Any],
    *,
    signal_id: str,
    symbol: str,
    product_id: int,
    open_direction: str,
    size: int,
    planned_price: float | None = None,
    stop_price: float | None = None,
) -> OrderIntent:
    if open_direction not in {"bullish", "bearish"}:
        raise ValueError("Exit order intent requires bullish or bearish open direction.")
    if int(size) <= 0:
        raise ValueError("Exit order intent size must be positive.")
    exit_action = definition.get("exit_action") or {}
    configured_mode = str(exit_action.get("order_type") or exit_action.get("mode") or "market")
    order_type = "limit_order" if configured_mode in {"limit", "limit_order", "limit_at_liquidity"} else "market_order"
    if order_type == "limit_order" and planned_price is None:
        raise ValueError("Limit exit order intent requires a planned price.")
    side = "sell" if open_direction == "bullish" else "buy"
    strategy_id = str(definition.get("id") or "")
    return OrderIntent(
        client_order_id=make_client_order_id(strategy_id, symbol, signal_id, side),
        strategy_id=strategy_id,
        signal_id=signal_id,
        symbol=symbol,
        product_id=int(product_id),
        side=side,
        size=int(size),
        order_type=order_type,
        limit_price=planned_price if order_type == "limit_order" else None,
        stop_price=stop_price,
        time_in_force=str(exit_action.get("time_in_force") or "gtc"),
        post_only=bool(exit_action.get("post_only", False)),
        reduce_only=True,
    )
