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
from trading_ai.watchlist import PaperDecisionPipeline, WatchlistRunResult


@dataclass(frozen=True)
class IndianContinuousConfig:
    symbols: tuple[str, ...] = ("NIFTY", "BANKNIFTY", "FINNIFTY")
    interval_seconds: float = 60.0
    iterations: int = 0
    stop_loss: float = 1000.0
    target: float = 2000.0
    apply_exits: bool = False
    enforce_session_risk: bool = True
    max_open_positions: int | None = 3
    max_positions_per_symbol: int | None = 1
    max_open_risk: float | None = 3000.0
    strategy_mode: str = "unified"
    equity_entry_notional: float | None = None
    banknifty_option_lot_size: int = 30


@dataclass(frozen=True)
class IndianIterationReport:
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
                f"Indian Paper Iteration {self.iteration}",
                "========================",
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


class IndianContinuousPaperRunner:
    def __init__(
        self,
        app_config: AppConfig,
        run_config: IndianContinuousConfig | None = None,
        *,
        pipeline: PaperDecisionPipeline | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.app_config = app_config
        self.run_config = run_config or IndianContinuousConfig()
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
            equity_entry_notional=self.run_config.equity_entry_notional,
            banknifty_option_lot_size=self.run_config.banknifty_option_lot_size,
        )
        self.positions = (
            PaperPositionStore(app_config.positions.file_path)
            if app_config.positions.enabled
            else None
        )

    def run_iteration(self, iteration: int) -> IndianIterationReport:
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
        return IndianIterationReport(
            iteration=iteration,
            timestamp=datetime.now(),
            watchlist=watchlist,
            mtm=mtm,
            exits=exits,
            session_risk=session_risk,
            open_positions=self.positions.open_positions() if self.positions else [],
        )

    def run(
        self,
        on_report: Callable[[IndianIterationReport], None] | None = None,
    ) -> list[IndianIterationReport]:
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
        profile = self.strategy_profiles.active_profile("nse")
        params = profile.exit_strategy.parameters
        engine = ExitRuleEngine(
            ExitRuleConfig(
                stop_loss=self.run_config.stop_loss,
                target=self.run_config.target,
                min_hold_bars=int(params.get("min_hold_bars", 5)),
                atr_stop_multiplier=float(params.get("atr_stop_multiplier", 2.0)),
                atr_target_multiplier=float(params.get("atr_target_multiplier", 3.0)),
                signal_exit_enabled=profile.exit_strategy.name != "fixed",
                exit_strategy=profile.exit_strategy.name,
                risk_reward_mode=profile.exit_strategy.risk_reward_mode,
            )
        )
        contexts = self._exit_signal_contexts()
        if self.run_config.apply_exits and self.positions is not None:
            return engine.apply(mtm, self.positions, contexts)
        return engine.evaluate(mtm, contexts)

    def _exit_signal_contexts(self) -> dict[str, ExitSignalContext]:
        contexts = {}
        features_by_symbol = getattr(
            self.pipeline, "_last_features_by_symbol", {}
        )
        for position in self.positions.open_positions() if self.positions else []:
            symbol = str(position.get("symbol", ""))
            features = features_by_symbol.get(symbol)
            if features is None:
                continue
            contexts[str(position["position_id"])] = ExitSignalContext(
                direction=str(position.get("direction", "")),
                technical_history_count=features.technical_history_count,
                entry_technical_history_count=int(
                    position.get("entry_technical_history_count", 0)
                ),
                ema_fast=features.ema_fast,
                ema_slow=features.ema_slow,
                previous_ema_fast=features.previous_ema_fast,
                previous_ema_slow=features.previous_ema_slow,
                supertrend_direction=features.supertrend_direction,
                atr=features.atr,
            )
        return contexts

    def _journal_summary(self):
        if not self.app_config.journal.enabled:
            return summarize_journal([])
        return summarize_journal(TradeJournal(self.app_config.journal.file_path).read_all())
