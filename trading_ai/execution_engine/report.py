from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
import json
from typing import Any


@dataclass(frozen=True)
class SymbolJournalSummary:
    symbol: str
    total: int
    accepted: int
    rejected: int
    average_confidence: float
    latest_status: str
    latest_strategy: str


@dataclass(frozen=True)
class JournalSummary:
    total: int
    accepted: int
    rejected: int
    average_confidence: float
    by_status: dict[str, int]
    by_strategy: dict[str, int]
    by_symbol: list[SymbolJournalSummary]

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2)

    def to_text(self) -> str:
        lines = [
            "Paper Journal Summary",
            "=====================",
            f"Total decisions: {self.total}",
            f"Accepted: {self.accepted}",
            f"Rejected: {self.rejected}",
            f"Average confidence: {self.average_confidence:.2f}",
            "",
            "By status:",
        ]
        lines.extend(f"- {status}: {count}" for status, count in sorted(self.by_status.items()))
        lines.append("")
        lines.append("By strategy:")
        lines.extend(
            f"- {strategy}: {count}" for strategy, count in sorted(self.by_strategy.items())
        )
        lines.append("")
        lines.append("By symbol:")
        lines.append("symbol,total,accepted,rejected,avg_confidence,latest_status,latest_strategy")
        lines.extend(
            (
                f"{item.symbol},{item.total},{item.accepted},{item.rejected},"
                f"{item.average_confidence:.2f},{item.latest_status},{item.latest_strategy}"
            )
            for item in self.by_symbol
        )
        return "\n".join(lines)


def summarize_journal(rows: list[dict[str, Any]]) -> JournalSummary:
    if not rows:
        return JournalSummary(
            total=0,
            accepted=0,
            rejected=0,
            average_confidence=0.0,
            by_status={},
            by_strategy={},
            by_symbol=[],
        )

    accepted = sum(1 for row in rows if row.get("approved") is True)
    rejected = len(rows) - accepted
    average_confidence = _average(row.get("confidence", 0.0) for row in rows)
    by_status = dict(Counter(str(row.get("status", "UNKNOWN")) for row in rows))
    by_strategy = dict(Counter(str(row.get("strategy", "unknown")) for row in rows))

    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        grouped[str(row.get("symbol", "UNKNOWN"))].append(row)

    by_symbol = []
    for symbol, symbol_rows in sorted(grouped.items()):
        latest = symbol_rows[-1]
        symbol_accepted = sum(1 for row in symbol_rows if row.get("approved") is True)
        by_symbol.append(
            SymbolJournalSummary(
                symbol=symbol,
                total=len(symbol_rows),
                accepted=symbol_accepted,
                rejected=len(symbol_rows) - symbol_accepted,
                average_confidence=_average(
                    row.get("confidence", 0.0) for row in symbol_rows
                ),
                latest_status=str(latest.get("status", "UNKNOWN")),
                latest_strategy=str(latest.get("strategy", "unknown")),
            )
        )

    return JournalSummary(
        total=len(rows),
        accepted=accepted,
        rejected=rejected,
        average_confidence=average_confidence,
        by_status=by_status,
        by_strategy=by_strategy,
        by_symbol=by_symbol,
    )


def _average(values) -> float:
    numbers = [float(value) for value in values]
    if not numbers:
        return 0.0
    return round(sum(numbers) / len(numbers), 2)
