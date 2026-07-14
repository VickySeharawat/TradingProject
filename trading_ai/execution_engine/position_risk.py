from __future__ import annotations

from dataclasses import dataclass, replace

from trading_ai.models import TradeRecommendation


@dataclass(frozen=True)
class PositionRiskConfig:
    stop_loss: float
    max_open_positions: int | None = None
    max_positions_per_symbol: int | None = None
    max_open_risk: float | None = None
    max_average_reentries: int = 1


class PositionRiskGate:
    def __init__(self, config: PositionRiskConfig) -> None:
        self.config = config

    def evaluate(
        self,
        recommendation: TradeRecommendation,
        open_positions: list[dict],
    ) -> TradeRecommendation:
        if not recommendation.approved:
            return recommendation

        rejection = self._rejection_reason(recommendation, open_positions)
        if rejection is None:
            return recommendation

        return replace(
            recommendation,
            approved=False,
            rejected_reasons=list(recommendation.rejected_reasons) + [rejection],
        )

    def _rejection_reason(
        self,
        recommendation: TradeRecommendation,
        open_positions: list[dict],
    ) -> str | None:
        matching_positions = [
            position
            for position in open_positions
            if str(position.get("symbol")) == recommendation.symbol
        ]
        if recommendation.position_action == "AVERAGE" and matching_positions:
            if len(matching_positions) != 1:
                return "Average re-entry requires exactly one open symbol position."
            position = matching_positions[0]
            if str(position.get("direction")) != recommendation.direction.value:
                return "Average re-entry direction conflicts with the open position."
            if str(position.get("strategy")) != recommendation.strategy.value:
                return "Average re-entry strategy conflicts with the open position."
            reentries = max(int(position.get("entry_count") or 1) - 1, 0)
            if reentries >= self.config.max_average_reentries:
                return (
                    "Average re-entry limit active: "
                    f"max_average_reentries_{self.config.max_average_reentries}"
                )
            return None

        open_count = len(open_positions)
        if (
            self.config.max_open_positions is not None
            and open_count >= self.config.max_open_positions
        ):
            return (
                "Position limit active: "
                f"max_open_positions_{self.config.max_open_positions}"
            )

        symbol_count = sum(
            1
            for position in open_positions
            if str(position.get("symbol")) == recommendation.symbol
        )
        if (
            self.config.max_positions_per_symbol is not None
            and symbol_count >= self.config.max_positions_per_symbol
        ):
            return (
                "Position limit active: "
                f"max_positions_per_symbol_{recommendation.symbol}_"
                f"{self.config.max_positions_per_symbol}"
            )

        projected_open_risk = (open_count + 1) * abs(self.config.stop_loss)
        if (
            self.config.max_open_risk is not None
            and projected_open_risk > abs(self.config.max_open_risk)
        ):
            return (
                "Position limit active: "
                f"max_open_risk_{abs(self.config.max_open_risk):g}"
            )

        return None
