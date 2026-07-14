from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any


class ExecutionAlertStore:
    def __init__(self, file_path: str = "data/delta_execution_alerts.jsonl") -> None:
        self.file_path = Path(file_path)

    def emit(self, category: str, message: str, *, severity: str = "warning", context: dict[str, Any] | None = None) -> dict[str, Any]:
        row = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "category": category,
            "severity": severity,
            "message": message,
            "context": context or {},
        }
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        with self.file_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, sort_keys=True) + "\n")
        return row

    def read_all(self) -> list[dict[str, Any]]:
        if not self.file_path.exists():
            return []
        return [json.loads(line) for line in self.file_path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
