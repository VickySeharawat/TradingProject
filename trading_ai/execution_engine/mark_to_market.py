from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
import re
from typing import Protocol


class LatestPriceProvider(Protocol):
    def get_latest_context(self, symbol: str):
        """Return a market context with a latest snapshot for symbol."""


@dataclass(frozen=True)
class LegMark:
    symbol: str
    side: str
    quantity: int
    entry_price: float
    last_price: float | None
    unrealized_pnl: float | None
    error: str | None = None


@dataclass(frozen=True)
class PositionMark:
    position_id: str
    symbol: str
    strategy: str
    unrealized_pnl: float
    legs: list[LegMark]
    errors: list[str] = field(default_factory=list)
    exposure_quantity: float = 0.0


@dataclass(frozen=True)
class MarkToMarketReport:
    total_unrealized_pnl: float
    positions: list[PositionMark]
    errors: dict[str, list[str]]

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2)

    def to_text(self) -> str:
        lines = [
            "Paper Mark-to-Market",
            "====================",
            f"Total unrealized PnL: {self.total_unrealized_pnl:.2f}",
            "",
            "Positions:",
            "position_id,symbol,strategy,unrealized_pnl,errors",
        ]
        lines.extend(
            (
                f"{position.position_id},{position.symbol},{position.strategy},"
                f"{position.unrealized_pnl:.2f},{' | '.join(position.errors)}"
            )
            for position in self.positions
        )
        return "\n".join(lines)


class MarkToMarketEngine:
    def __init__(self, market_data_provider: LatestPriceProvider) -> None:
        self.market_data_provider = market_data_provider

    def mark_positions(self, positions: list[dict]) -> MarkToMarketReport:
        marks = [self._mark_position(position) for position in positions]
        return MarkToMarketReport(
            total_unrealized_pnl=round(
                sum(position.unrealized_pnl for position in marks),
                2,
            ),
            positions=marks,
            errors={
                position.position_id: position.errors
                for position in marks
                if position.errors
            },
        )

    def _mark_position(self, position: dict) -> PositionMark:
        position_size = float(position.get("position_size") or 1.0)
        entry_prices = position.get("entry_prices") or {}
        leg_marks = []
        errors = []

        for leg in position.get("legs", []):
            leg_mark = self._mark_leg(
                leg,
                entry_prices,
                position_size,
                fallback_symbol=str(position.get("symbol", "")),
            )
            leg_marks.append(leg_mark)
            if leg_mark.error:
                errors.append(f"{leg_mark.symbol}: {leg_mark.error}")

        return PositionMark(
            position_id=str(position.get("position_id", "UNKNOWN")),
            symbol=str(position.get("symbol", "UNKNOWN")),
            strategy=str(position.get("strategy", "unknown")),
            unrealized_pnl=round(
                sum(mark.unrealized_pnl or 0.0 for mark in leg_marks),
                2,
            ),
            legs=leg_marks,
            errors=errors,
            exposure_quantity=sum(
                abs(mark.quantity) * position_size for mark in leg_marks
            ),
        )

    def _mark_leg(
        self,
        leg: dict,
        entry_prices: dict,
        position_size: float,
        fallback_symbol: str,
    ) -> LegMark:
        symbol = str(leg.get("symbol", "UNKNOWN"))
        side = str(leg.get("side", "")).upper()
        quantity = int(leg.get("quantity") or 0)
        entry_price = float(leg.get("entry_price") or entry_prices.get(symbol) or 0.0)

        if entry_price <= 0:
            return LegMark(
                symbol=symbol,
                side=side,
                quantity=quantity,
                entry_price=entry_price,
                last_price=None,
                unrealized_pnl=None,
                error="Missing entry price.",
            )

        latest, error = self._latest_price(symbol)
        if latest is None and fallback_symbol and not _looks_like_option_symbol(symbol):
            latest, error = self._latest_price(fallback_symbol)

        if latest is None:
            return LegMark(
                symbol=symbol,
                side=side,
                quantity=quantity,
                entry_price=entry_price,
                last_price=None,
                unrealized_pnl=None,
                error=error,
            )

        direction = -1 if side == "SELL" else 1
        pnl = (
            (float(latest) - entry_price)
            * quantity
            * position_size
            * direction
        )
        return LegMark(
            symbol=symbol,
            side=side,
            quantity=quantity,
            entry_price=entry_price,
            last_price=float(latest),
            unrealized_pnl=round(pnl, 2),
        )

    def _latest_price(self, symbol: str) -> tuple[float | None, str | None]:
        try:
            return (
                float(self.market_data_provider.get_latest_context(symbol).snapshot.last_price),
                None,
            )
        except Exception as exc:
            return None, str(exc)


def _looks_like_option_symbol(symbol: str) -> bool:
    return re.search(r"\d+(?:\.\d+)?\s*(CE|PE)$", symbol) is not None
