from __future__ import annotations

import json
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from trading_ai.models import (
    Bias,
    PaperExecutionResult,
    PaperPosition,
    PositionStatus,
    RiskLevel,
    Strategy,
    TradeLeg,
)


class PaperPositionStore:
    def __init__(self, file_path: str) -> None:
        self.file_path = Path(file_path)

    def open_from_execution(self, result: PaperExecutionResult) -> PaperPosition | None:
        recommendation = result.recommendation
        if not recommendation.approved or result.status != "PAPER_ORDER_CREATED":
            return None

        if recommendation.position_action == "AVERAGE":
            averaged = self._average_from_execution(result)
            if averaged is not None:
                return averaged

        position = PaperPosition(
            position_id=self._next_position_id(),
            opened_at=datetime.now(),
            symbol=recommendation.symbol,
            strategy=recommendation.strategy,
            direction=recommendation.direction,
            legs=recommendation.legs,
            entry_confidence=recommendation.confidence,
            risk_level=recommendation.risk_level,
            position_size=recommendation.position_size,
            entry_prices={
                leg.symbol: float(leg.entry_price or 0.0)
                for leg in recommendation.legs
            },
            opened_from_journal_id=result.journal_id,
            entry_technical_history_count=recommendation.entry_technical_history_count,
        )
        positions = self._read_positions()
        positions.append(position)
        self._write_positions(positions)
        return position

    def _average_from_execution(
        self,
        result: PaperExecutionResult,
    ) -> PaperPosition | None:
        recommendation = result.recommendation
        positions = self._read_positions()
        updated_position = None
        updated = []
        for position in positions:
            matches = (
                position.status == PositionStatus.OPEN
                and position.symbol == recommendation.symbol
                and position.strategy == recommendation.strategy
                and position.direction == recommendation.direction
            )
            if not matches:
                updated.append(position)
                continue

            new_legs = _average_legs(position.legs, recommendation.legs)
            entry_count = position.entry_count + 1
            updated_position = replace(
                position,
                legs=new_legs,
                entry_prices={
                    leg.symbol: float(leg.entry_price or 0.0)
                    for leg in new_legs
                },
                entry_confidence=(
                    (position.entry_confidence * position.entry_count)
                    + recommendation.confidence
                )
                / entry_count,
                entry_count=entry_count,
                average_entry_journal_ids=[
                    *position.average_entry_journal_ids,
                    *([result.journal_id] if result.journal_id else []),
                ],
            )
            updated.append(updated_position)

        if updated_position is not None:
            self._write_positions(updated)
        return updated_position

    def close(
        self,
        position_id: str,
        exit_reason: str,
        realized_pnl: float | None = None,
    ) -> PaperPosition:
        positions = self._read_positions()
        updated = []
        closed_position = None
        for position in positions:
            if position.position_id == position_id:
                if position.status == PositionStatus.CLOSED:
                    raise ValueError(f"Paper position is already closed: {position_id}")
                closed_position = replace(
                    position,
                    status=PositionStatus.CLOSED,
                    closed_at=datetime.now(),
                    exit_reason=exit_reason,
                    realized_pnl=realized_pnl,
                )
                updated.append(closed_position)
            else:
                updated.append(position)

        if closed_position is None:
            raise ValueError(f"Paper position not found: {position_id}")

        self._write_positions(updated)
        return closed_position

    def update_peak_unrealized(self, values: dict[str, float]) -> None:
        """Persist favorable PnL high-water marks used by paper trailing exits."""
        positions = self._read_positions()
        changed = False
        updated = []
        for position in positions:
            value = float(values.get(position.position_id, position.peak_unrealized_pnl))
            peak = max(position.peak_unrealized_pnl, value, 0.0)
            if position.status == PositionStatus.OPEN and peak != position.peak_unrealized_pnl:
                position = replace(position, peak_unrealized_pnl=peak)
                changed = True
            updated.append(position)
        if changed:
            self._write_positions(updated)

    def runtime_states(self) -> dict[str, dict]:
        return {
            position.position_id: {
                "peak_unrealized_pnl": position.peak_unrealized_pnl,
            }
            for position in self._read_positions()
            if position.status == PositionStatus.OPEN
        }

    def read_all(self) -> list[dict]:
        return [position.to_dict() for position in self._read_positions()]

    def open_positions(self) -> list[dict]:
        return [
            position.to_dict()
            for position in self._read_positions()
            if position.status == PositionStatus.OPEN
        ]

    def _next_position_id(self) -> str:
        return f"position-{len(self._read_positions()) + 1:06d}"

    def _read_positions(self) -> list[PaperPosition]:
        if not self.file_path.exists():
            return []

        with self.file_path.open("r", encoding="utf-8-sig") as positions_file:
            payload = json.load(positions_file)

        return [_position_from_dict(item) for item in payload]

    def _write_positions(self, positions: list[PaperPosition]) -> None:
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        with self.file_path.open("w", encoding="utf-8") as positions_file:
            json.dump(
                [position.to_dict() for position in positions],
                positions_file,
                indent=2,
                sort_keys=True,
            )


def _position_from_dict(payload: dict) -> PaperPosition:
    return PaperPosition(
        position_id=payload["position_id"],
        opened_at=datetime.fromisoformat(payload["opened_at"]),
        symbol=payload["symbol"],
        strategy=Strategy(payload["strategy"]),
        direction=Bias(payload["direction"]),
        legs=[_leg_from_dict(item) for item in payload["legs"]],
        entry_confidence=float(payload["entry_confidence"]),
        risk_level=RiskLevel(payload["risk_level"]),
        position_size=float(payload["position_size"]),
        entry_prices={
            key: float(value)
            for key, value in payload.get("entry_prices", {}).items()
        },
        status=PositionStatus(payload.get("status", PositionStatus.OPEN.value)),
        opened_from_journal_id=payload.get("opened_from_journal_id"),
        entry_count=int(payload.get("entry_count", 1)),
        average_entry_journal_ids=[
            str(value)
            for value in payload.get("average_entry_journal_ids", [])
        ],
        entry_technical_history_count=int(
            payload.get("entry_technical_history_count", 0)
        ),
        peak_unrealized_pnl=float(payload.get("peak_unrealized_pnl", 0.0)),
        closed_at=(
            datetime.fromisoformat(payload["closed_at"])
            if payload.get("closed_at")
            else None
        ),
        exit_reason=payload.get("exit_reason"),
        realized_pnl=(
            float(payload["realized_pnl"])
            if payload.get("realized_pnl") is not None
            else None
        ),
    )


def _leg_from_dict(payload: dict | TradeLeg) -> TradeLeg:
    if isinstance(payload, TradeLeg):
        return payload
    return TradeLeg(
        symbol=payload["symbol"],
        side=payload["side"],
        quantity=int(payload["quantity"]),
        entry_price=(
            float(payload["entry_price"])
            if payload.get("entry_price") is not None
            else None
        ),
    )


def _average_legs(
    existing_legs: list[TradeLeg],
    added_legs: list[TradeLeg],
) -> list[TradeLeg]:
    existing = {(leg.symbol, leg.side): leg for leg in existing_legs}
    added = {(leg.symbol, leg.side): leg for leg in added_legs}
    if existing.keys() != added.keys():
        raise ValueError("Average re-entry legs must match the open position.")

    averaged = []
    for key, current in existing.items():
        addition = added[key]
        current_price = float(current.entry_price or 0.0)
        added_price = float(addition.entry_price or 0.0)
        if current_price <= 0 or added_price <= 0:
            raise ValueError("Average re-entry requires valid paper entry prices.")
        quantity = current.quantity + addition.quantity
        average_price = (
            (current_price * current.quantity)
            + (added_price * addition.quantity)
        ) / quantity
        averaged.append(
            replace(
                current,
                quantity=quantity,
                entry_price=round(average_price, 8),
            )
        )
    return averaged
