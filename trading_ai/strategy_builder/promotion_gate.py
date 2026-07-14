from __future__ import annotations

from typing import Any
import json
from pathlib import Path


def evaluate_promotion_gate(
    backtest: dict[str, Any],
    out_of_sample: dict[str, Any],
    walk_forward: dict[str, Any],
    *,
    forward_paper_days: int = 0,
    reconciliation_errors: int = 0,
    unhandled_exceptions: int = 0,
    testnet_execution_passed: bool = False,
    operator_approved: bool = False,
    thresholds: dict[str, Any] | None = None,
) -> dict[str, Any]:
    limits = {
        "backtest_trades": 100,
        "out_of_sample_trades": 30,
        "forward_paper_days": 7,
        "profit_factor": 1.2,
        **(thresholds or {}),
    }
    checks = {
        "backtest_trades": backtest.get("metrics", {}).get("total_trades", 0) >= limits["backtest_trades"],
        "out_of_sample_trades": out_of_sample.get("metrics", {}).get("total_trades", 0) >= limits["out_of_sample_trades"],
        "positive_expectancy": out_of_sample.get("metrics", {}).get("expectancy", 0.0) > 0,
        "profit_factor": (out_of_sample.get("metrics", {}).get("profit_factor") or 0.0) >= limits["profit_factor"],
        "walk_forward_stable": bool(walk_forward.get("stable", False)),
        "forward_paper_duration": forward_paper_days >= limits["forward_paper_days"],
        "reconciliation_clean": reconciliation_errors == 0,
        "exceptions_clean": unhandled_exceptions == 0,
    }
    if limits.get("max_drawdown") is not None:
        checks["max_drawdown"] = float(out_of_sample.get("metrics", {}).get("max_drawdown", float("inf"))) <= float(limits["max_drawdown"])
    failed = [name for name, passed in checks.items() if not passed]
    validation_passed = not failed
    live_eligible = validation_passed and testnet_execution_passed and operator_approved
    return {
        "passed": validation_passed,
        "checks": checks,
        "failed_checks": failed,
        "thresholds": limits,
        "testnet_eligible": validation_passed,
        "testnet_execution_passed": bool(testnet_execution_passed),
        "operator_approved": bool(operator_approved),
        "live_eligible": live_eligible,
        "reason": (
            "Live eligible after validation, testnet execution, and operator approval."
            if live_eligible
            else "Validation passed; testnet execution and operator approval are still required."
            if validation_passed
            else "Promotion blocked: " + ", ".join(failed)
        ),
    }


class ValidationReportStore:
    def __init__(self, directory: str = "data/strategy_builder/validation_reports") -> None:
        self.directory = Path(directory)

    def save(self, strategy_id: str, report: dict[str, Any]) -> dict[str, Any]:
        safe_id = "".join(char for char in strategy_id if char.isalnum() or char in {"-", "_"})
        if not safe_id:
            raise ValueError("A safe strategy id is required for validation reports.")
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self.directory / f"{safe_id}.json"
        temp = path.with_suffix(".json.tmp")
        temp.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        temp.replace(path)
        return report

    def load(self, strategy_id: str) -> dict[str, Any] | None:
        safe_id = "".join(char for char in strategy_id if char.isalnum() or char in {"-", "_"})
        path = self.directory / f"{safe_id}.json"
        if not path.exists():
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8-sig"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid validation report: {exc}") from exc
        return payload if isinstance(payload, dict) else None
