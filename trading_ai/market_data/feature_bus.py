from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


@dataclass(frozen=True)
class FeatureSnapshot:
    symbol: str
    timeframe: str
    features: dict[str, Any]
    captured_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "timeframe": self.timeframe,
            "features": dict(self.features),
            "captured_at": self.captured_at,
        }


class FeatureBus:
    def __init__(self) -> None:
        self._latest: dict[tuple[str, str], FeatureSnapshot] = {}

    def publish(self, symbol: str, timeframe: str, features: dict[str, Any]) -> FeatureSnapshot:
        snapshot = FeatureSnapshot(
            symbol=_normalize(symbol),
            timeframe=str(timeframe or "1m"),
            features=dict(features),
        )
        self._latest[(snapshot.symbol, snapshot.timeframe)] = snapshot
        return snapshot

    def latest(self, symbol: str, timeframe: str = "1m") -> FeatureSnapshot | None:
        return self._latest.get((_normalize(symbol), str(timeframe or "1m")))

    def latest_for_symbol(self, symbol: str) -> list[FeatureSnapshot]:
        normalized = _normalize(symbol)
        return [
            snapshot
            for (row_symbol, _), snapshot in sorted(self._latest.items())
            if row_symbol == normalized
        ]


def _normalize(symbol: str) -> str:
    normalized = str(symbol or "").strip().upper()
    if not normalized:
        raise ValueError("Feature snapshot symbol is required.")
    return normalized
