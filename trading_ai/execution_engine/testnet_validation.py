from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any


REQUIRED_TESTNET_CHECKS = (
    "place_order",
    "cancel_order",
    "partial_fill",
    "rejection",
    "network_failure",
    "duplicate_prevention",
    "restart_recovery",
    "bracket_order",
    "reconciliation",
)


def record_testnet_lifecycle(
    store: Any,
    check: str,
    *,
    passed: bool,
    evidence: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Best-effort evidence hook for authenticated testnet lifecycle checks."""
    if store is None:
        return None
    try:
        return store.record(check, passed=passed, evidence=evidence)
    except ValueError:
        return None


class TestnetValidationStore:
    __test__ = False

    def __init__(self, file_path: str = "data/strategy_builder/testnet_validation.json") -> None:
        self.file_path = Path(file_path)

    def initialize(self, *, base_url: str, authenticated: bool) -> dict[str, Any]:
        payload = {
            "environment": "testnet",
            "base_url": base_url,
            "authenticated": bool(authenticated),
            "checks": {},
            "started_at": datetime.now(timezone.utc).isoformat(),
            "completed_at": None,
        }
        return self._write(payload)

    def record(self, check: str, *, passed: bool, evidence: dict[str, Any] | None = None) -> dict[str, Any]:
        if check not in REQUIRED_TESTNET_CHECKS:
            raise ValueError(f"Unknown testnet validation check: {check}.")
        payload = self._read()
        if payload.get("environment") != "testnet":
            raise ValueError("Initialize authenticated testnet validation before recording checks.")
        payload.setdefault("checks", {})[check] = {
            "passed": bool(passed),
            "evidence": evidence or {},
            "recorded_at": datetime.now(timezone.utc).isoformat(),
        }
        report = self._report(payload)
        if report["passed"]:
            payload["completed_at"] = datetime.now(timezone.utc).isoformat()
        return self._write(payload)

    def report(self) -> dict[str, Any]:
        return self._report(self._read())

    def _report(self, payload: dict[str, Any]) -> dict[str, Any]:
        checks = payload.get("checks") or {}
        missing = [name for name in REQUIRED_TESTNET_CHECKS if name not in checks]
        failed = [name for name in REQUIRED_TESTNET_CHECKS if name in checks and not checks[name].get("passed")]
        passed = bool(payload.get("authenticated")) and not missing and not failed
        return {
            **payload,
            "required_checks": list(REQUIRED_TESTNET_CHECKS),
            "missing_checks": missing,
            "failed_checks": failed,
            "passed": passed,
        }

    def _read(self) -> dict[str, Any]:
        if not self.file_path.exists():
            return {}
        try:
            payload = json.loads(self.file_path.read_text(encoding="utf-8-sig"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid testnet validation report: {exc}") from exc
        return payload if isinstance(payload, dict) else {}

    def _write(self, payload: dict[str, Any]) -> dict[str, Any]:
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.file_path.with_suffix(self.file_path.suffix + ".tmp")
        temp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        temp.replace(self.file_path)
        return self._report(payload)
