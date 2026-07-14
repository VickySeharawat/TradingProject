from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
from threading import Event, Thread
import time
from typing import Any

from trading_ai.execution_engine.delta_client import DeltaRestClient
from trading_ai.execution_engine.order_intent import OrderIntent, OrderIntentStore
from trading_ai.execution_engine.testnet_validation import record_testnet_lifecycle


OPEN_STATES = {"intended", "sent", "open", "pending", "partially_filled", "cancel_failed", "send_failed"}


class ReconciliationReportStore:
    """Durable fail-closed evidence consumed by the production live guard."""

    def __init__(self, file_path: str = "data/strategy_builder/delta_reconciliation.json") -> None:
        self.file_path = Path(file_path)

    def save(self, report: dict[str, Any]) -> dict[str, Any]:
        payload = {**report, "recorded_at": datetime.now(timezone.utc).isoformat()}
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.file_path.with_suffix(self.file_path.suffix + ".tmp")
        temporary.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        temporary.replace(self.file_path)
        return payload

    def load(self) -> dict[str, Any]:
        if not self.file_path.exists():
            return {"clean": False, "reason": "No reconciliation evidence exists."}
        try:
            payload = json.loads(self.file_path.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError):
            return {"clean": False, "reason": "Reconciliation evidence is unreadable."}
        return payload if isinstance(payload, dict) else {"clean": False, "reason": "Reconciliation evidence is invalid."}


class DeltaOrderReconciler:
    def __init__(
        self,
        client: DeltaRestClient,
        store: OrderIntentStore,
        *,
        report_store: ReconciliationReportStore | None = None,
        testnet_validation=None,
        alerts=None,
    ) -> None:
        self.client = client
        self.store = store
        self.report_store = report_store
        self.testnet_validation = testnet_validation
        self.alerts = alerts

    def reconcile(self) -> dict[str, Any]:
        updated: list[OrderIntent] = []
        errors: list[str] = []
        for intent in self.store.latest().values():
            if not intent.exchange_order_id or intent.status in {"filled", "cancelled", "rejected"}:
                continue
            try:
                response = self.client.get_order(intent.exchange_order_id)
                result = response.get("result") or response
                status = str(result.get("state") or result.get("status") or intent.status).lower()
                unfilled = int(result.get("unfilled_size", max(intent.size - intent.filled_size, 0)))
                updated.append(
                    self.store.transition(
                        intent,
                        status,
                        filled_size=max(0, intent.size - unfilled),
                        response=response,
                    )
                )
                filled_size = max(0, intent.size - unfilled)
                if 0 < filled_size < intent.size:
                    self._record_testnet("partial_fill", True, {"client_order_id": intent.client_order_id, "filled_size": filled_size, "size": intent.size})
            except Exception as exc:
                errors.append(f"{intent.client_order_id}: {exc}")
        report = {
            "checked": len(self.store.latest()),
            "updated": [row.to_dict() for row in updated],
            "errors": errors,
            "clean": not errors,
        }
        if not errors and updated:
            self._record_testnet("restart_recovery", True, {"updated": len(updated), "checked": report["checked"]})
        return report

    def reconcile_account(self, expected_positions: dict[str, int] | None = None) -> dict[str, Any]:
        """Compare durable intents and expected positions with authoritative account state."""
        expected_positions = {str(k): int(v) for k, v in (expected_positions or {}).items() if int(v) != 0}
        errors: list[str] = []
        try:
            orders_response = self.client.get_open_orders()
            positions_response = self.client.get_positions()
        except Exception as exc:
            report = {
                "clean": False,
                "errors": [str(exc)],
                "unknown_exchange_orders": [],
                "missing_exchange_orders": [],
                "position_mismatches": [],
            }
            return self.report_store.save(report) if self.report_store else report

        exchange_orders = _result_rows(orders_response)
        exchange_positions = _result_rows(positions_response)
        local_open = {
            row.client_order_id: row
            for row in self.store.latest().values()
            if row.status in OPEN_STATES and row.status != "send_failed"
        }
        exchange_by_client = {
            str(row.get("client_order_id")): row
            for row in exchange_orders
            if str(row.get("client_order_id") or "")
        }
        unknown = sorted(set(exchange_by_client) - set(local_open))
        missing = sorted(
            client_id for client_id, row in local_open.items()
            if row.exchange_order_id and client_id not in exchange_by_client
        )

        actual_positions: dict[str, int] = {}
        for row in exchange_positions:
            symbol = str(row.get("product_symbol") or row.get("symbol") or row.get("product", {}).get("symbol") or "")
            if not symbol:
                continue
            size = int(float(row.get("size") or row.get("net_size") or 0))
            if size:
                actual_positions[symbol] = size
        position_mismatches = [
            {"symbol": symbol, "expected": expected_positions.get(symbol, 0), "actual": actual_positions.get(symbol, 0)}
            for symbol in sorted(set(expected_positions) | set(actual_positions))
            if expected_positions.get(symbol, 0) != actual_positions.get(symbol, 0)
        ]
        clean = not errors and not unknown and not missing and not position_mismatches
        report = {
            "clean": clean,
            "errors": errors,
            "unknown_exchange_orders": unknown,
            "missing_exchange_orders": missing,
            "position_mismatches": position_mismatches,
            "local_open_orders": len(local_open),
            "exchange_open_orders": len(exchange_orders),
            "expected_positions": expected_positions,
            "exchange_positions": actual_positions,
        }
        self._record_testnet("reconciliation", clean, report)
        if not clean and self.alerts is not None:
            self.alerts.emit(
                "reconciliation_failed",
                "Delta account reconciliation is not clean.",
                severity="critical",
                context={
                    "unknown_exchange_orders": unknown,
                    "missing_exchange_orders": missing,
                    "position_mismatches": position_mismatches,
                    "errors": errors,
                },
            )
        if clean:
            self._record_testnet("restart_recovery", True, {"local_open_orders": len(local_open), "exchange_open_orders": len(exchange_orders)})
        return self.report_store.save(report) if self.report_store else report

    def _record_testnet(self, check: str, passed: bool, evidence: dict[str, Any]) -> None:
        if self.client.config.environment != "testnet":
            return
        record_testnet_lifecycle(self.testnet_validation, check, passed=passed, evidence=evidence)


class DeltaReconciliationLoop:
    """Runs account reconciliation on a bounded interval until stopped."""

    def __init__(
        self,
        reconciler: DeltaOrderReconciler,
        *,
        expected_positions_provider=None,
        interval_seconds: float = 30.0,
        clock_sleep=time.sleep,
    ) -> None:
        if interval_seconds <= 0:
            raise ValueError("interval_seconds must be positive.")
        self.reconciler = reconciler
        self.expected_positions_provider = expected_positions_provider or (lambda: {})
        self.interval_seconds = float(interval_seconds)
        self.clock_sleep = clock_sleep
        self._stopped = Event()
        self._thread: Thread | None = None
        self.last_report: dict[str, Any] | None = None
        self.iterations = 0

    def run_once(self) -> dict[str, Any]:
        expected = self.expected_positions_provider()
        self.last_report = self.reconciler.reconcile_account(expected)
        self.iterations += 1
        return self.last_report

    def run_forever(self) -> None:
        while not self._stopped.is_set():
            self.run_once()
            if self._stopped.wait(self.interval_seconds):
                break

    def start(self) -> dict[str, Any]:
        if self._thread and self._thread.is_alive():
            return self.status()
        self._stopped.clear()
        self._thread = Thread(target=self.run_forever, daemon=True)
        self._thread.start()
        return self.status()

    def stop(self, timeout: float = 5.0) -> dict[str, Any]:
        self._stopped.set()
        if self._thread:
            self._thread.join(timeout=timeout)
        return self.status()

    def status(self) -> dict[str, Any]:
        return {
            "active": bool(self._thread and self._thread.is_alive()),
            "interval_seconds": self.interval_seconds,
            "iterations": self.iterations,
            "last_report": self.last_report,
        }


def _result_rows(response: dict[str, Any]) -> list[dict[str, Any]]:
    result = response.get("result", response)
    if isinstance(result, dict):
        result = result.get("orders") or result.get("positions") or result.get("data") or []
    return [row for row in result if isinstance(row, dict)] if isinstance(result, list) else []
