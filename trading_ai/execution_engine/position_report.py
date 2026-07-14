from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import json


@dataclass(frozen=True)
class PositionSummary:
    total: int
    open: int
    closed: int
    by_symbol: dict[str, int]
    by_strategy: dict[str, int]

    def to_json(self) -> str:
        return json.dumps(
            {
                "total": self.total,
                "open": self.open,
                "closed": self.closed,
                "by_symbol": self.by_symbol,
                "by_strategy": self.by_strategy,
            },
            indent=2,
        )

    def to_text(self) -> str:
        lines = [
            "Paper Position Summary",
            "======================",
            f"Total positions: {self.total}",
            f"Open: {self.open}",
            f"Closed: {self.closed}",
            "",
            "By symbol:",
        ]
        lines.extend(f"- {symbol}: {count}" for symbol, count in sorted(self.by_symbol.items()))
        lines.append("")
        lines.append("By strategy:")
        lines.extend(
            f"- {strategy}: {count}" for strategy, count in sorted(self.by_strategy.items())
        )
        return "\n".join(lines)


def summarize_positions(rows: list[dict]) -> PositionSummary:
    open_count = sum(1 for row in rows if row.get("status") == "open")
    closed_count = sum(1 for row in rows if row.get("status") == "closed")
    return PositionSummary(
        total=len(rows),
        open=open_count,
        closed=closed_count,
        by_symbol=dict(Counter(str(row.get("symbol", "UNKNOWN")) for row in rows)),
        by_strategy=dict(Counter(str(row.get("strategy", "unknown")) for row in rows)),
    )
