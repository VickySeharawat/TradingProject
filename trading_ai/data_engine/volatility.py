from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from math import log
from statistics import pstdev

from trading_ai.models import MarketSnapshot


@dataclass(frozen=True)
class VolatilityFeatures:
    history_count: int
    realized_volatility_pct: float | None
    iv_history_count: int
    iv_percentile: float | None


@dataclass(frozen=True)
class _VolatilityObservation:
    timestamp: datetime
    close: float
    iv: float | None


class VolatilityFeatureHistory:
    def __init__(self, *, history_limit: int = 200, realized_period: int = 20) -> None:
        if history_limit < realized_period + 1:
            raise ValueError("Volatility history limit is too small for realized volatility.")
        self.history_limit = history_limit
        self.realized_period = realized_period
        self._observations: dict[str, list[_VolatilityObservation]] = {}

    def update(self, snapshot: MarketSnapshot, *, option_iv: float | None) -> VolatilityFeatures:
        rows = [
            row
            for row in self._observations.get(snapshot.symbol, [])
            if row.timestamp != snapshot.timestamp
        ]
        rows.append(
            _VolatilityObservation(
                timestamp=snapshot.timestamp,
                close=snapshot.close,
                iv=option_iv if option_iv is not None and option_iv > 0 else None,
            )
        )
        rows.sort(key=lambda row: row.timestamp)
        rows = rows[-self.history_limit :]
        self._observations[snapshot.symbol] = rows
        return self.latest(snapshot.symbol)

    def latest(self, symbol: str) -> VolatilityFeatures:
        rows = self._observations.get(symbol, [])
        if not rows:
            return VolatilityFeatures(
                history_count=0,
                realized_volatility_pct=None,
                iv_history_count=0,
                iv_percentile=None,
            )
        iv_values = [row.iv for row in rows if row.iv is not None]
        current_iv = rows[-1].iv
        return VolatilityFeatures(
            history_count=len(rows),
            realized_volatility_pct=_realized_volatility(rows, self.realized_period),
            iv_history_count=len(iv_values),
            iv_percentile=_percentile_rank(iv_values, current_iv),
        )


def _realized_volatility(
    rows: list[_VolatilityObservation],
    period: int,
) -> float | None:
    if len(rows) < period + 1:
        return None
    selected = rows[-(period + 1) :]
    if any(row.close <= 0 for row in selected):
        return None
    returns = [
        log(current.close / previous.close)
        for previous, current in zip(selected[:-1], selected[1:])
    ]
    return pstdev(returns) * 100


def _percentile_rank(values: list[float], current: float | None) -> float | None:
    if current is None or len(values) < 2:
        return None
    return (sum(value <= current for value in values) / len(values)) * 100
