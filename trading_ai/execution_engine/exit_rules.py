from __future__ import annotations

from dataclasses import asdict, dataclass
import json

from trading_ai.execution_engine.mark_to_market import MarkToMarketReport, PositionMark
from trading_ai.execution_engine.positions import PaperPositionStore


@dataclass(frozen=True)
class ExitRuleConfig:
    stop_loss: float
    target: float
    min_hold_bars: int = 5
    atr_stop_multiplier: float = 2.0
    atr_target_multiplier: float = 3.0
    signal_exit_enabled: bool = True
    exit_strategy: str = "legacy_signal"
    risk_reward_mode: str = "fixed"
    move_sl_to_breakeven_at_r: float = 0.0
    trail_after_r: float = 1.0


@dataclass(frozen=True)
class ExitSignalContext:
    direction: str
    technical_history_count: int
    entry_technical_history_count: int
    timeframe: str = "1m"
    ema_fast: float | None = None
    ema_slow: float | None = None
    previous_ema_fast: float | None = None
    previous_ema_slow: float | None = None
    supertrend_direction: str = "unknown"
    consensus_strength: float | None = None
    atr: float | None = None
    crypto: bool = False


@dataclass(frozen=True)
class ExitDecision:
    position_id: str
    symbol: str
    unrealized_pnl: float
    action: str
    reason: str
    errors: list[str]


@dataclass(frozen=True)
class ExitEvaluationReport:
    decisions: list[ExitDecision]
    applied: list[str]

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2)

    def to_text(self) -> str:
        lines = [
            "Paper Exit Evaluation",
            "=====================",
            "position_id,symbol,unrealized_pnl,action,reason,errors",
        ]
        lines.extend(
            (
                f"{decision.position_id},{decision.symbol},"
                f"{decision.unrealized_pnl:.2f},{decision.action},"
                f"{decision.reason},{' | '.join(decision.errors)}"
            )
            for decision in self.decisions
        )
        if self.applied:
            lines.append("")
            lines.append("Applied closes:")
            lines.extend(f"- {position_id}" for position_id in self.applied)
        return "\n".join(lines)


class ExitRuleEngine:
    def __init__(self, config: ExitRuleConfig) -> None:
        self.config = config

    def evaluate(
        self,
        mtm_report: MarkToMarketReport,
        signal_contexts: dict[str, ExitSignalContext] | None = None,
        position_states: dict[str, dict] | None = None,
    ) -> ExitEvaluationReport:
        contexts = signal_contexts or {}
        states = position_states or {}
        return ExitEvaluationReport(
            decisions=[
                self._decision_for_position(
                    mark,
                    contexts.get(mark.position_id),
                    states.get(mark.position_id),
                )
                for mark in mtm_report.positions
            ],
            applied=[],
        )

    def apply(
        self,
        mtm_report: MarkToMarketReport,
        position_store: PaperPositionStore,
        signal_contexts: dict[str, ExitSignalContext] | None = None,
    ) -> ExitEvaluationReport:
        position_store.update_peak_unrealized(
            {mark.position_id: mark.unrealized_pnl for mark in mtm_report.positions}
        )
        evaluation = self.evaluate(
            mtm_report,
            signal_contexts,
            position_store.runtime_states(),
        )
        applied = []
        for decision in evaluation.decisions:
            if decision.action == "CLOSE":
                position_store.close(
                    decision.position_id,
                    decision.reason,
                    realized_pnl=decision.unrealized_pnl,
                )
                applied.append(decision.position_id)
        return ExitEvaluationReport(decisions=evaluation.decisions, applied=applied)

    def _decision_for_position(
        self,
        mark: PositionMark,
        context: ExitSignalContext | None,
        position_state: dict | None,
    ) -> ExitDecision:
        if mark.errors:
            return ExitDecision(
                position_id=mark.position_id,
                symbol=mark.symbol,
                unrealized_pnl=mark.unrealized_pnl,
                action="HOLD",
                reason="pricing_error",
                errors=mark.errors,
            )

        stop_loss = abs(self.config.stop_loss)
        target = abs(self.config.target)
        if context and context.crypto and context.atr is not None:
            stop_loss = (
                self.config.atr_stop_multiplier
                * context.atr
                * mark.exposure_quantity
            )
            target = (
                self.config.atr_target_multiplier
                * context.atr
                * mark.exposure_quantity
            )

        if stop_loss > 0 and mark.unrealized_pnl <= -stop_loss:
            return ExitDecision(
                position_id=mark.position_id,
                symbol=mark.symbol,
                unrealized_pnl=mark.unrealized_pnl,
                action="CLOSE",
                reason=f"stop_loss_hit_{stop_loss:g}",
                errors=[],
            )

        peak_pnl = max(
            float((position_state or {}).get("peak_unrealized_pnl", 0.0)),
            mark.unrealized_pnl,
            0.0,
        )
        breakeven_r = max(self.config.move_sl_to_breakeven_at_r, 0.0)
        if (
            stop_loss > 0
            and breakeven_r > 0
            and peak_pnl >= stop_loss * breakeven_r
            and mark.unrealized_pnl <= 0
        ):
            return ExitDecision(
                position_id=mark.position_id,
                symbol=mark.symbol,
                unrealized_pnl=mark.unrealized_pnl,
                action="CLOSE",
                reason=f"breakeven_protection_after_{breakeven_r:g}R",
                errors=[],
            )

        bars_held = (
            context.technical_history_count - context.entry_technical_history_count
            if context
            else 0
        )
        strategy = self.config.exit_strategy
        if (
            self.config.signal_exit_enabled
            and context
            and context.entry_technical_history_count > 0
            and bars_held >= self.config.min_hold_bars
            and _exit_strategy_triggered(strategy, context)
        ):
            reason = (
                f"signal_reversal_after_{bars_held}_bars"
                if strategy == "legacy_signal"
                else f"{strategy}_exit_after_{bars_held}_bars"
            )
            return ExitDecision(
                position_id=mark.position_id,
                symbol=mark.symbol,
                unrealized_pnl=mark.unrealized_pnl,
                action="CLOSE",
                reason=reason,
                errors=[],
            )

        if (
            strategy == "legacy_signal"
            and context
            and mark.unrealized_pnl > 0
            and context.consensus_strength is not None
            and context.consensus_strength < 0.35
        ):
            return ExitDecision(
                position_id=mark.position_id,
                symbol=mark.symbol,
                unrealized_pnl=mark.unrealized_pnl,
                action="CLOSE",
                reason="profitable_consensus_breakdown",
                errors=[],
            )

        if target > 0 and mark.unrealized_pnl >= target:
            return ExitDecision(
                position_id=mark.position_id,
                symbol=mark.symbol,
                unrealized_pnl=mark.unrealized_pnl,
                action="CLOSE",
                reason=f"target_hit_{target:g}",
                errors=[],
            )

        if strategy == "atr_trailing" and context and context.atr is not None:
            trail_distance = (
                self.config.atr_stop_multiplier
                * context.atr
                * mark.exposure_quantity
            )
            arm_at = stop_loss * max(self.config.trail_after_r, 0.0)
            if (
                trail_distance > 0
                and peak_pnl >= arm_at
                and mark.unrealized_pnl <= peak_pnl - trail_distance
            ):
                return ExitDecision(
                    position_id=mark.position_id,
                    symbol=mark.symbol,
                    unrealized_pnl=mark.unrealized_pnl,
                    action="CLOSE",
                    reason=f"atr_trailing_stop_from_peak_{peak_pnl:g}",
                    errors=[],
                )

        return ExitDecision(
            position_id=mark.position_id,
            symbol=mark.symbol,
            unrealized_pnl=mark.unrealized_pnl,
            action="HOLD",
            reason="within_thresholds",
            errors=[],
        )


def _signal_reversed(context: ExitSignalContext) -> bool:
    if None in {
        context.ema_fast,
        context.ema_slow,
        context.previous_ema_fast,
        context.previous_ema_slow,
    }:
        return False
    if context.direction == "bullish":
        ema_crossed = (
            context.previous_ema_fast >= context.previous_ema_slow
            and context.ema_fast < context.ema_slow
        )
        return context.supertrend_direction == "bearish" and ema_crossed
    if context.direction == "bearish":
        ema_crossed = (
            context.previous_ema_fast <= context.previous_ema_slow
            and context.ema_fast > context.ema_slow
        )
        return context.supertrend_direction == "bullish" and ema_crossed
    return False


def _exit_strategy_triggered(strategy: str, context: ExitSignalContext) -> bool:
    if strategy == "fixed":
        return False
    if strategy == "legacy_signal":
        return _signal_reversed(context)
    if strategy == "supertrend_reversal":
        if context.direction == "bullish":
            return context.supertrend_direction == "bearish"
        if context.direction == "bearish":
            return context.supertrend_direction == "bullish"
        return False
    if strategy == "ema_reversal":
        return _ema_crossed_against_position(context)
    return False


def _ema_crossed_against_position(context: ExitSignalContext) -> bool:
    if None in {
        context.ema_fast,
        context.ema_slow,
        context.previous_ema_fast,
        context.previous_ema_slow,
    }:
        return False
    if context.direction == "bullish":
        return (
            context.previous_ema_fast >= context.previous_ema_slow
            and context.ema_fast < context.ema_slow
        )
    if context.direction == "bearish":
        return (
            context.previous_ema_fast <= context.previous_ema_slow
            and context.ema_fast > context.ema_slow
        )
    return False
