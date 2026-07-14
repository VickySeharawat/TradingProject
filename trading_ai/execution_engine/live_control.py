from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from typing import Any


def _digest(payload: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class OperatorApprovalStore:
    def __init__(self, file_path: str = "data/strategy_builder/live_operator_approval.json") -> None:
        self.file_path = Path(file_path)

    @staticmethod
    def confirmation_phrase(strategy_id: str) -> str:
        return f"ENABLE LIVE {strategy_id}"

    def approve(
        self,
        strategy_id: str,
        confirmation: str,
        *,
        validation_report: dict[str, Any],
        testnet_report: dict[str, Any],
        guard_report: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if confirmation != self.confirmation_phrase(strategy_id):
            raise ValueError("Live approval confirmation phrase does not match.")
        if not validation_report.get("promotion_gate", {}).get("passed", False):
            raise ValueError("Validation promotion gate has not passed.")
        if not testnet_report.get("passed", False):
            raise ValueError("Authenticated testnet validation has not passed.")
        payload = {
            "strategy_id": strategy_id,
            "approved": True,
            "approved_at": datetime.now(timezone.utc).isoformat(),
            "validation_digest": _digest(validation_report),
            "testnet_digest": _digest(testnet_report),
        }
        if guard_report is not None:
            payload["guard_digest"] = _digest(guard_report)
        return self._write(payload)

    def revoke(self, *, reason: str = "operator") -> dict[str, Any]:
        payload = self._read()
        payload.update({"approved": False, "revoked_at": datetime.now(timezone.utc).isoformat(), "revoke_reason": reason})
        return self._write(payload)

    def current(
        self,
        strategy_id: str,
        *,
        validation_report: dict[str, Any],
        testnet_report: dict[str, Any],
        guard_report: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        payload = self._read()
        guard_current = True
        if guard_report is not None or payload.get("guard_digest"):
            guard_current = bool(payload.get("guard_digest") and guard_report is not None and payload.get("guard_digest") == _digest(guard_report))
        valid = bool(
            payload.get("approved")
            and payload.get("strategy_id") == strategy_id
            and payload.get("validation_digest") == _digest(validation_report)
            and payload.get("testnet_digest") == _digest(testnet_report)
            and guard_current
        )
        return {**payload, "current": valid}

    def _read(self) -> dict[str, Any]:
        if not self.file_path.exists():
            return {}
        try:
            payload = json.loads(self.file_path.read_text(encoding="utf-8-sig"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid live operator approval: {exc}") from exc
        return payload if isinstance(payload, dict) else {}

    def _write(self, payload: dict[str, Any]) -> dict[str, Any]:
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.file_path.with_suffix(self.file_path.suffix + ".tmp")
        temp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        temp.replace(self.file_path)
        return dict(payload)
