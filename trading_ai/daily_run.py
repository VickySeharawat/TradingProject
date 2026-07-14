from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
from enum import Enum
import json
from typing import Any

from trading_ai.config import AppConfig, default_config
from trading_ai.execution_engine.exit_rules import (
    ExitEvaluationReport,
    ExitRuleConfig,
    ExitRuleEngine,
)
from trading_ai.execution_engine.mark_to_market import MarkToMarketEngine, MarkToMarketReport
from trading_ai.execution_engine.position_risk import PositionRiskConfig
from trading_ai.execution_engine.positions import PaperPositionStore
from trading_ai.execution_engine.journal import TradeJournal
from trading_ai.execution_engine.report import JournalSummary, summarize_journal
from trading_ai.execution_engine.risk_config_summary import RiskConfigSummary
from trading_ai.execution_engine.session_risk import (
    SessionRiskSummary,
    summarize_session_risk,
)
from trading_ai.watchlist import PaperDecisionPipeline, WatchlistRunResult


@dataclass(frozen=True)
class DailyRunConfig:
    stop_loss: float = 1000.0
    target: float = 2000.0
    apply_exits: bool = False
    enforce_session_risk: bool = True
    max_open_positions: int | None = None
    max_positions_per_symbol: int | None = None
    max_open_risk: float | None = None
    strategy_mode: str = "unified"


@dataclass(frozen=True)
class DailyRunReport:
    watchlist: WatchlistRunResult
    mtm: MarkToMarketReport
    exits: ExitEvaluationReport
    session_risk: SessionRiskSummary
    risk_config: RiskConfigSummary

    def to_json(self) -> str:
        def default(value: Any) -> Any:
            if isinstance(value, Enum):
                return value.value
            if isinstance(value, datetime):
                return value.isoformat()
            return str(value)

        return json.dumps(asdict(self), default=default, indent=2)

    def to_text(self) -> str:
        accepted = sum(
            1 for result in self.watchlist.results if result.recommendation.approved
        )
        rejected = len(self.watchlist.results) - accepted
        close_suggestions = [
            decision for decision in self.exits.decisions if decision.action == "CLOSE"
        ]
        lines = [
            "Daily Paper Run",
            "===============",
            f"Watchlist decisions: {len(self.watchlist.results)}",
            f"Accepted: {accepted}",
            f"Rejected: {rejected}",
            f"Errors: {len(self.watchlist.errors)}",
            f"Realized PnL: {self.session_risk.realized_pnl:.2f}",
            f"Open-position MTM PnL: {self.mtm.total_unrealized_pnl:.2f}",
            f"Open risk: {self.session_risk.open_risk:.2f}",
            f"Stop trading: {self.session_risk.stop_trading} ({self.session_risk.stop_reason})",
            f"Risk config: stop_loss={self.risk_config.stop_loss:g}, target={self.risk_config.target:g}, "
            f"session_gate={self.risk_config.session_risk_gate}, "
            f"max_open_positions={format_limit(self.risk_config.max_open_positions)}, "
            f"max_positions_per_symbol={format_limit(self.risk_config.max_positions_per_symbol)}, "
            f"max_open_risk={format_limit(self.risk_config.max_open_risk)}",
            f"Exit close suggestions: {len(close_suggestions)}",
            f"Applied closes: {len(self.exits.applied)}",
        ]
        if self.watchlist.errors:
            lines.append("")
            lines.append("Watchlist errors:")
            lines.extend(
                f"- {symbol}: {error}"
                for symbol, error in sorted(self.watchlist.errors.items())
            )
        return "\n".join(lines)


class DailyPaperRunner:
    def __init__(
        self,
        app_config: AppConfig | None = None,
        run_config: DailyRunConfig | None = None,
        *,
        pipeline: PaperDecisionPipeline | None = None,
    ) -> None:
        self.app_config = app_config or default_config()
        self.run_config = run_config or DailyRunConfig()
        self._pipeline_override = pipeline

    def run(self, symbols: list[str]) -> DailyRunReport:
        pipeline = self._pipeline_override or PaperDecisionPipeline(
            self.app_config,
            position_risk_config=PositionRiskConfig(
                stop_loss=self.run_config.stop_loss,
                max_open_positions=self.run_config.max_open_positions,
                max_positions_per_symbol=self.run_config.max_positions_per_symbol,
                max_open_risk=self.run_config.max_open_risk,
            ),
            strategy_mode=self.run_config.strategy_mode,
        )
        positions = (
            PaperPositionStore(self.app_config.positions.file_path)
            if self.app_config.positions.enabled
            else None
        )
        open_positions_before_run = positions.open_positions() if positions else []
        pre_run_mtm = MarkToMarketEngine(pipeline.market_data_provider).mark_positions(
            open_positions_before_run
        )
        pre_run_risk = summarize_session_risk(
            journal=_stored_journal_summary(self.app_config),
            positions=positions.read_all() if positions else [],
            mtm=pre_run_mtm,
            stop_loss=self.run_config.stop_loss,
        )
        if self.run_config.enforce_session_risk and pre_run_risk.stop_trading:
            pipeline.session_stop_reason = pre_run_risk.stop_reason

        watchlist_result = pipeline.run_watchlist(symbols)

        open_positions = positions.open_positions() if positions else []
        mtm_report = MarkToMarketEngine(pipeline.market_data_provider).mark_positions(
            open_positions
        )
        exit_engine = ExitRuleEngine(
            ExitRuleConfig(
                stop_loss=self.run_config.stop_loss,
                target=self.run_config.target,
            )
        )
        exit_report = (
            exit_engine.apply(mtm_report, positions)
            if self.run_config.apply_exits and positions is not None
            else exit_engine.evaluate(mtm_report)
        )
        position_rows = positions.read_all() if positions else []
        session_risk = summarize_session_risk(
            journal=_watchlist_journal_summary(watchlist_result),
            positions=position_rows,
            mtm=mtm_report,
            stop_loss=self.run_config.stop_loss,
        )

        return DailyRunReport(
            watchlist=watchlist_result,
            mtm=mtm_report,
            exits=exit_report,
            session_risk=session_risk,
            risk_config=RiskConfigSummary(
                stop_loss=self.run_config.stop_loss,
                target=self.run_config.target,
                session_risk_gate=self.run_config.enforce_session_risk,
                max_open_positions=self.run_config.max_open_positions,
                max_positions_per_symbol=self.run_config.max_positions_per_symbol,
                max_open_risk=self.run_config.max_open_risk,
            ),
        )


def _watchlist_journal_summary(result: WatchlistRunResult) -> JournalSummary:
    accepted = sum(1 for item in result.results if item.recommendation.approved)
    rejected = len(result.results) - accepted
    return JournalSummary(
        total=len(result.results),
        accepted=accepted,
        rejected=rejected,
        average_confidence=0.0,
        by_status={},
        by_strategy={},
        by_symbol=[],
    )


def _stored_journal_summary(app_config: AppConfig) -> JournalSummary:
    if not app_config.journal.enabled:
        return summarize_journal([])
    return summarize_journal(TradeJournal(app_config.journal.file_path).read_all())


def format_limit(value) -> str:
    if value is None:
        return "none"
    return f"{value:g}" if isinstance(value, float) else str(value)
