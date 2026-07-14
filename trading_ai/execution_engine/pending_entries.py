from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
import json
from pathlib import Path
from typing import Any
from uuid import uuid4


@dataclass(frozen=True)
class PendingEntry:
    entry_id: str
    symbol: str
    side: str
    signal_price: float
    planned_entry_price: float
    status: str = "waiting"
    reason: str = ""
    created_at: str = field(default_factory=lambda: datetime.now().isoformat())
    expires_after_candles: int = 5
    min_score_while_waiting: float = 70.0
    recommendation: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def create(
        cls,
        *,
        symbol: str,
        side: str,
        signal_price: float,
        planned_entry_price: float,
        reason: str,
        expires_after_candles: int,
        min_score_while_waiting: float,
        recommendation: dict[str, Any] | None = None,
    ) -> "PendingEntry":
        return cls(
            entry_id=f"entry-{uuid4().hex[:12]}",
            symbol=symbol,
            side=side,
            signal_price=signal_price,
            planned_entry_price=planned_entry_price,
            reason=reason,
            expires_after_candles=expires_after_candles,
            min_score_while_waiting=min_score_while_waiting,
            recommendation=recommendation or {},
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class PendingEntryStore:
    def __init__(self, file_path: str = "data/pending_entries.json") -> None:
        self.file_path = Path(file_path)

    def read_all(self) -> list[dict[str, Any]]:
        if not self.file_path.exists():
            return []
        try:
            payload = json.loads(self.file_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid pending entry store: {exc}") from exc
        if isinstance(payload, list):
            return [row for row in payload if isinstance(row, dict)]
        return []

    def waiting(self) -> list[dict[str, Any]]:
        return [row for row in self.read_all() if row.get("status") == "waiting"]

    def append(self, entry: PendingEntry) -> PendingEntry:
        rows = self.read_all()
        rows.append(entry.to_dict())
        self._write(rows)
        return entry

    def update_status(self, entry_id: str, status: str, *, reason: str | None = None) -> dict[str, Any]:
        rows = self.read_all()
        updated: dict[str, Any] | None = None
        for row in rows:
            if row.get("entry_id") != entry_id:
                continue
            row["status"] = status
            if reason is not None:
                row["reason"] = reason
            row["updated_at"] = datetime.now().isoformat()
            updated = row
            break
        if updated is None:
            raise ValueError(f"Pending entry not found: {entry_id}")
        self._write(rows)
        return updated

    def _write(self, rows: list[dict[str, Any]]) -> None:
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        self.file_path.write_text(
            json.dumps(rows, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
