from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
from enum import Enum
import json
import time
from typing import Any, Callable

from trading_ai.config import AppConfig
from trading_ai.execution_engine.exit_rules import (
    ExitEvaluationReport,
    ExitRuleConfig,
    ExitRuleEngine,
    ExitSignalContext,
)
from trading_ai.execution_engine.journal import TradeJournal
from trading_ai.execution_engine.mark_to_market import MarkToMarketEngine, MarkToMarketReport
from trading_ai.execution_engine.position_risk import PositionRiskConfig
from trading_ai.execution_engine.positions import PaperPositionStore
from trading_ai.execution_engine.report import summarize_journal
from trading_ai.execution_engine.session_risk import SessionRiskSummary, summarize_session_risk
from trading_ai.strategy_profile import StrategyProfileStore
from trading_ai.models import FeatureSet, TimeframeTechnicalFeatures
from trading_ai.watchlist import PaperDecisionPipeline, WatchlistRunResult
from trading_ai.strategy_builder import ForwardPaperTracker


@dataclass(frozen=True)
class DeltaContinuousConfig:
    symbols: tuple[str, ...] = ("BTCUSD", "ETHUSD")
    interval_seconds: float = 5.0
    iterations: int = 0
    stop_loss: float = 1000.0
    target: float = 2000.0
    apply_exits: bool = False
    enforce_session_risk: bool = True
    max_open_positions: int = 2
    max_positions_per_symbol: int = 1
    max_open_risk: float | None = 2000.0
    strategy_mode: str = "unified"
    forward_paper_file: str | None = None


@dataclass(frozen=True)
class DeltaIterationReport:
    iteration: int
    timestamp: datetime
    watchlist: WatchlistRunResult
    mtm: MarkToMarketReport
    exits: ExitEvaluationReport
    session_risk: SessionRiskSummary
    open_positions: list[dict]

    def to_json(self) -> str:
        def default(value: Any) -> Any:
            if isinstance(value, Enum):
                return value.value
            if isinstance(value, datetime):
                return value.isoformat()
            return str(value)

        return json.dumps(asdict(self), default=default, indent=2)

    def to_text(self) -> str:
        accepted = sum(1 for item in self.watchlist.results if item.recommendation.approved)
        rejected = len(self.watchlist.results) - accepted
        return "\n".join(
            [
                f"Delta Paper Iteration {self.iteration}",
                "=======================",
                f"Accepted: {accepted}",
                f"Rejected: {rejected}",
                f"Errors: {len(self.watchlist.errors)}",
                f"Open positions: {len(self.open_positions)}",
                f"Unrealized PnL: {self.mtm.total_unrealized_pnl:.2f}",
                f"Realized PnL: {self.session_risk.realized_pnl:.2f}",
                f"Stop trading: {self.session_risk.stop_trading} ({self.session_risk.stop_reason})",
                f"Applied exits: {len(self.exits.applied)}",
            ]
        )


class DeltaContinuousPaperRunner:
    def __init__(
        self,
        app_config: AppConfig,
        run_config: DeltaContinuousConfig | None = None,
        *,
        pipeline: PaperDecisionPipeline | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.app_config = app_config
        self.run_config = run_config or DeltaContinuousConfig()
        self.sleep = sleep
        self.strategy_profiles = StrategyProfileStore()
        self.pipeline = pipeline or PaperDecisionPipeline(
            app_config,
            position_risk_config=PositionRiskConfig(
                stop_loss=self.run_config.stop_loss,
                max_open_positions=self.run_config.max_open_positions,
                max_positions_per_symbol=self.run_config.max_positions_per_symbol,
                max_open_risk=self.run_config.max_open_risk,
            ),
            strategy_mode=self.run_config.strategy_mode,
        )
        self.positions = (
            PaperPositionStore(app_config.positions.file_path)
            if app_config.positions.enabled
            else None
        )
        self.forward_paper = (
            ForwardPaperTracker(self.run_config.forward_paper_file)
            if self.run_config.forward_paper_file
            else None
        )

    def run_iteration(self, iteration: int) -> DeltaIterationReport:
        self._apply_session_gate()
        watchlist = self.pipeline.run_watchlist(list(self.run_config.symbols))
        mtm = self._mark_open_positions()
        exits = self._evaluate_exits(mtm)
        if exits.applied:
            mtm = self._mark_open_positions()
        rows = self.positions.read_all() if self.positions else []
        session_risk = summarize_session_risk(
            journal=self._journal_summary(),
            positions=rows,
            mtm=mtm,
            stop_loss=self.run_config.stop_loss,
        )
        report = DeltaIterationReport(
            iteration=iteration,
            timestamp=datetime.now(),
            watchlist=watchlist,
            mtm=mtm,
            exits=exits,
            session_risk=session_risk,
            open_positions=self.positions.open_positions() if self.positions else [],
        )
        if self.forward_paper is not None:
            definition = self.pipeline.strategy_builder_store.active(
                "crypto",
                self.pipeline.strategy_profile_store.load(),
            )
            self.forward_paper.record_iteration(
                str(definition["id"]),
                decisions=len(watchlist.results),
                accepted_decisions=sum(1 for item in watchlist.results if item.recommendation.approved),
                closed_trades=len(exits.applied),
                unhandled_exceptions=len(watchlist.errors),
            )
        return report

    def run(
        self,
        on_report: Callable[[DeltaIterationReport], None] | None = None,
    ) -> list[DeltaIterationReport]:
        reports = []
        iteration = 1
        while self.run_config.iterations <= 0 or iteration <= self.run_config.iterations:
            report = self.run_iteration(iteration)
            reports.append(report)
            if on_report is not None:
                on_report(report)
            iteration += 1
            if self.run_config.iterations <= 0 or iteration <= self.run_config.iterations:
                self.sleep(self.run_config.interval_seconds)
        return reports

    def _apply_session_gate(self) -> None:
        if not self.run_config.enforce_session_risk:
            self.pipeline.session_stop_reason = None
            return
        mtm = self._mark_open_positions()
        risk = summarize_session_risk(
            journal=self._journal_summary(),
            positions=self.positions.read_all() if self.positions else [],
            mtm=mtm,
            stop_loss=self.run_config.stop_loss,
        )
        self.pipeline.session_stop_reason = risk.stop_reason if risk.stop_trading else None

    def _mark_open_positions(self) -> MarkToMarketReport:
        return MarkToMarketEngine(self.pipeline.market_data_provider).mark_positions(
            self.positions.open_positions() if self.positions else []
        )

    def _evaluate_exits(self, mtm: MarkToMarketReport) -> ExitEvaluationReport:
        profile = self.strategy_profiles.active_profile("crypto")
        definition = getattr(self.pipeline, "strategy_definition", None) or {}
        risk_policy = definition.get("risk_policy") or asdict(profile.risk_limits)
        exit_action = definition.get("exit_action") or asdict(profile.exit_strategy)
        params = exit_action.get("parameters") or {}
        stop_loss = float(risk_policy.get("stop_loss", self.run_config.stop_loss))
        target = float(risk_policy.get("target", self.run_config.target))
        engine = ExitRuleEngine(
            ExitRuleConfig(
                stop_loss=stop_loss,
                target=target,
                min_hold_bars=int(params.get("min_hold_bars", 5)),
                atr_stop_multiplier=float(params.get("atr_stop_multiplier", 2.0)),
                atr_target_multiplier=float(params.get("atr_target_multiplier", 3.0)),
                signal_exit_enabled=str(exit_action.get("name", "fixed")) != "fixed",
                exit_strategy=str(exit_action.get("name", "fixed")),
                risk_reward_mode=str(exit_action.get("risk_reward_mode", "fixed")),
                move_sl_to_breakeven_at_r=float(
                    params.get("move_sl_to_breakeven_at_r", 0.0)
                ),
                trail_after_r=float(params.get("trail_after_r", 1.0)),
            )
        )
        contexts = self._exit_signal_contexts(str(exit_action.get("timeframe", "1m")))
        if self.run_config.apply_exits and self.positions is not None:
            return engine.apply(mtm, self.positions, contexts)
        return engine.evaluate(mtm, contexts)

    def _exit_signal_contexts(self, timeframe: str = "1m") -> dict[str, ExitSignalContext]:
        contexts = {}
        features_by_symbol = getattr(
            self.pipeline, "_last_features_by_symbol", {}
        )
        for position in self.positions.open_positions() if self.positions else []:
            symbol = str(position.get("symbol", ""))
            features = features_by_symbol.get(symbol)
            if features is None:
                continue
            exit_features = _exit_features_for_timeframe(features, timeframe)
            contexts[str(position["position_id"])] = ExitSignalContext(
                direction=str(position.get("direction", "")),
                technical_history_count=exit_features.history_count,
                entry_technical_history_count=int(
                    position.get("entry_technical_history_count", 0)
                ),
                timeframe=timeframe,
                ema_fast=exit_features.ema_fast,
                ema_slow=exit_features.ema_slow,
                previous_ema_fast=exit_features.previous_ema_fast,
                previous_ema_slow=exit_features.previous_ema_slow,
                supertrend_direction=exit_features.supertrend_direction,
                atr=exit_features.atr,
                crypto=True,
            )
        return contexts

    def _journal_summary(self):
        if not self.app_config.journal.enabled:
            return summarize_journal([])
        return summarize_journal(TradeJournal(self.app_config.journal.file_path).read_all())


def _exit_features_for_timeframe(
    features: FeatureSet,
    timeframe: str,
) -> TimeframeTechnicalFeatures:
    if timeframe == "5m":
        return features.technical_5m
    if timeframe == "15m":
        return features.technical_15m
    return TimeframeTechnicalFeatures(
        history_count=features.technical_history_count,
        ema_fast=features.ema_fast,
        ema_slow=features.ema_slow,
        previous_ema_fast=features.previous_ema_fast,
        previous_ema_slow=features.previous_ema_slow,
        rsi=features.rsi,
        macd=features.macd,
        macd_signal=features.macd_signal,
        atr=features.atr,
        supertrend_direction=features.supertrend_direction,
        price_vs_vwap_pct=features.price_vs_vwap_pct,
    )
