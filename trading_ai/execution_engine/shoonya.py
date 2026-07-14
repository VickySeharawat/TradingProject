from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
import json
from pathlib import Path
from typing import Any

from trading_ai.config import ExecutionConfig
from trading_ai.models import TradeRecommendation


@dataclass(frozen=True)
class IntendedOrder:
    timestamp: datetime
    broker: str
    symbol: str
    strategy: str
    live_order_placement_enabled: bool
    legs: list[dict[str, Any]]
    reason: str

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["timestamp"] = self.timestamp.isoformat()
        return payload


class ShoonyaExecutionAdapter:
    def __init__(self, config: ExecutionConfig) -> None:
        self.config = config

    def prepare_order(self, recommendation: TradeRecommendation) -> IntendedOrder:
        if self.config.live_order_placement_enabled:
            raise NotImplementedError(
                "Shoonya live order placement is intentionally blocked until the live adapter is implemented and verified."
            )

        return IntendedOrder(
            timestamp=datetime.now(),
            broker="shoonya",
            symbol=recommendation.symbol,
            strategy=recommendation.strategy.value,
            live_order_placement_enabled=False,
            legs=[
                {
                    "symbol": leg.symbol,
                    "side": leg.side,
                    "quantity": leg.quantity,
                    "entry_price": leg.entry_price,
                }
                for leg in recommendation.legs
            ],
            reason="Recorded intended Shoonya order only. Live placement is disabled.",
        )


class IntendedOrderStore:
    def __init__(self, file_path: str) -> None:
        self.file_path = Path(file_path)

    def append(self, order: IntendedOrder) -> IntendedOrder:
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        with self.file_path.open("a", encoding="utf-8") as order_file:
            order_file.write(json.dumps(order.to_dict(), sort_keys=True) + "\n")
        return order

    def read_all(self) -> list[dict[str, Any]]:
        if not self.file_path.exists():
            return []
        rows = []
        with self.file_path.open("r", encoding="utf-8") as order_file:
            for line in order_file:
                if line.strip():
                    rows.append(json.loads(line))
        return rows
