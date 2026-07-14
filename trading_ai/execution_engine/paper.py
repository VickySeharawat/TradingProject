from __future__ import annotations

from typing import Any, TYPE_CHECKING

from trading_ai.models import PaperExecutionResult, TradeRecommendation

if TYPE_CHECKING:
    from trading_ai.execution_engine.shoonya import IntendedOrderStore, ShoonyaExecutionAdapter
    from trading_ai.execution_engine.entry_pricing import PaperEntryPricer
    from trading_ai.execution_engine.journal import TradeJournal
    from trading_ai.execution_engine.positions import PaperPositionStore


class PaperExecutionEngine:
    def __init__(
        self,
        journal: TradeJournal | None = None,
        position_store: PaperPositionStore | None = None,
        entry_pricer: PaperEntryPricer | None = None,
        broker_execution: ShoonyaExecutionAdapter | None = None,
        intended_order_store: IntendedOrderStore | None = None,
    ) -> None:
        self.journal = journal
        self.position_store = position_store
        self.entry_pricer = entry_pricer
        self.broker_execution = broker_execution
        self.intended_order_store = intended_order_store

    def execute(self, recommendation: TradeRecommendation, *, decision_evidence: dict[str, Any] | None = None) -> PaperExecutionResult:
        if not recommendation.approved:
            result = PaperExecutionResult(
                status="REJECTED",
                recommendation=recommendation,
                message="Trade rejected by risk gate. No paper order created.",
                journal_id=None,
                position_id=None,
                decision_evidence=decision_evidence or {},
            )
            return self._record(result)

        priced_recommendation = (
            self.entry_pricer.price(recommendation)
            if self.entry_pricer is not None
            else recommendation
        )
        broker_message = ""
        if self.broker_execution is not None:
            intended_order = self.broker_execution.prepare_order(priced_recommendation)
            if self.intended_order_store is not None:
                self.intended_order_store.append(intended_order)
            broker_message = " Shoonya intended order recorded; live placement is disabled."

        result = PaperExecutionResult(
            status="PAPER_ORDER_CREATED",
            recommendation=priced_recommendation,
            message=(
                "Paper average re-entry accepted. Existing position will use a "
                "weighted average price. Live broker APIs were not called."
                if priced_recommendation.position_action == "AVERAGE"
                else "Paper trade accepted. Live broker APIs were not called."
            )
            + broker_message,
            journal_id=None,
            position_id=None,
            decision_evidence=decision_evidence or {},
        )
        return self._record(result)

    def _record(self, result: PaperExecutionResult) -> PaperExecutionResult:
        recorded = result

        if self.journal is not None:
            entry = self.journal.append(recorded)
            recorded = PaperExecutionResult(
                status=recorded.status,
                recommendation=recorded.recommendation,
                message=recorded.message,
                journal_id=entry.journal_id,
                position_id=recorded.position_id,
                advisory_signals=recorded.advisory_signals,
                decision_evidence=recorded.decision_evidence,
            )

        if self.position_store is not None:
            position = self.position_store.open_from_execution(recorded)
            if position is not None:
                recorded = PaperExecutionResult(
                    status=recorded.status,
                    recommendation=recorded.recommendation,
                    message=recorded.message,
                    journal_id=recorded.journal_id,
                    position_id=position.position_id,
                    advisory_signals=recorded.advisory_signals,
                    decision_evidence=recorded.decision_evidence,
                )

        return recorded
