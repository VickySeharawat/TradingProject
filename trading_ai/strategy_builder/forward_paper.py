from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any


class ForwardPaperTracker:
    def __init__(self, file_path: str) -> None:
        self.file_path = Path(file_path)

    def start(self, strategy_id: str, *, now: datetime | None = None) -> dict[str, Any]:
        payload = self._read()
        if payload.get("strategy_id") == strategy_id and payload.get("started_at"):
            return payload
        timestamp = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat()
        payload = {
            "strategy_id": strategy_id,
            "started_at": timestamp,
            "last_iteration_at": timestamp,
            "iterations": 0,
            "decisions": 0,
            "accepted_decisions": 0,
            "closed_trades": 0,
            "unhandled_exceptions": 0,
            "reconciliation_errors": 0,
        }
        return self._write(payload)

    def record_iteration(
        self,
        strategy_id: str,
        *,
        decisions: int,
        accepted_decisions: int,
        closed_trades: int = 0,
        unhandled_exceptions: int = 0,
        reconciliation_errors: int = 0,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        payload = self.start(strategy_id, now=now)
        timestamp = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat()
        for key, value in {
            "iterations": 1,
            "decisions": decisions,
            "accepted_decisions": accepted_decisions,
            "closed_trades": closed_trades,
            "unhandled_exceptions": unhandled_exceptions,
            "reconciliation_errors": reconciliation_errors,
        }.items():
            payload[key] = int(payload.get(key, 0)) + int(value)
        payload["last_iteration_at"] = timestamp
        return self._write(payload)

    def report(self, *, now: datetime | None = None) -> dict[str, Any]:
        payload = self._read()
        if not payload.get("started_at"):
            return {**payload, "duration_days": 0.0, "clean": False}
        current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        started = datetime.fromisoformat(str(payload["started_at"])).astimezone(timezone.utc)
        return {
            **payload,
            "duration_days": round(max(0.0, (current - started).total_seconds() / 86_400.0), 4),
            "clean": int(payload.get("unhandled_exceptions", 0)) == 0 and int(payload.get("reconciliation_errors", 0)) == 0,
        }

    def _read(self) -> dict[str, Any]:
        if not self.file_path.exists():
            return {}
        try:
            value = json.loads(self.file_path.read_text(encoding="utf-8-sig"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid forward paper tracker: {exc}") from exc
        return value if isinstance(value, dict) else {}

    def _write(self, payload: dict[str, Any]) -> dict[str, Any]:
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.file_path.with_suffix(self.file_path.suffix + ".tmp")
        temp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        temp.replace(self.file_path)
        return dict(payload)
