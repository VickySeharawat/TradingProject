from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from trading_ai.models import PaperExecutionResult, TradeJournalEntry


class TradeJournal:
    def __init__(self, file_path: str) -> None:
        self.file_path = Path(file_path)

    def append(self, result: PaperExecutionResult) -> TradeJournalEntry:
        recommendation = result.recommendation
        journal_id = result.journal_id or self._next_journal_id()
        entry = TradeJournalEntry(
            journal_id=journal_id,
            timestamp=datetime.now(),
            status=result.status,
            symbol=recommendation.symbol,
            strategy=recommendation.strategy,
            direction=recommendation.direction,
            confidence=recommendation.confidence,
            risk_level=recommendation.risk_level,
            position_size=recommendation.position_size,
            approved=recommendation.approved,
            legs=recommendation.legs,
            reasons=recommendation.reasons,
            rejected_reasons=recommendation.rejected_reasons,
            agent_consensus=recommendation.agent_consensus,
            execution_mode=recommendation.execution_mode,
            message=result.message,
            decision_evidence=result.decision_evidence,
        )

        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        with self.file_path.open("a", encoding="utf-8") as journal_file:
            journal_file.write(json.dumps(entry.to_dict(), sort_keys=True) + "\n")

        return entry

    def read_all(self) -> list[dict]:
        if not self.file_path.exists():
            return []

        rows = []
        with self.file_path.open("r", encoding="utf-8") as journal_file:
            for line in journal_file:
                if line.strip():
                    rows.append(json.loads(line))
        return rows

    def _next_journal_id(self) -> str:
        return f"paper-{len(self.read_all()) + 1:06d}"
