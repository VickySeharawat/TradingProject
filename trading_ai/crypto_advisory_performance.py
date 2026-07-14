from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
import json
from pathlib import Path
import time
from typing import Any


_DIRECTION_BY_OPINION = {
    "bid_depth_dominant": "bullish",
    "ask_depth_dominant": "bearish",
    "positive_short_horizon_trend": "bullish",
    "negative_short_horizon_trend": "bearish",
    "positive_candle_trend": "bullish",
    "negative_candle_trend": "bearish",
    "top15_bid_depth_dominant": "bullish",
    "top15_ask_depth_dominant": "bearish",
    "aggressive_buy_flow": "bullish",
    "aggressive_sell_flow": "bearish",
    "bullish_long_build": "bullish",
    "bearish_short_build": "bearish",
    "bullish_short_covering": "bullish",
    "bearish_long_unwind": "bearish",
}


@dataclass(frozen=True)
class CryptoAgentPerformanceLedgerRow:
    captured_at: str
    symbol: str
    agent_name: str
    opinion: str
    confidence: float
    data_status: str
    direction: str | None
    reference_mark_price: float | None
    outcome_at: str | None
    outcome_mark_price: float | None
    return_pct: float | None
    evaluation_status: str
    correct: bool | None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class CryptoAdvisoryPerformanceEvaluator:
    def __init__(self, *, horizon_observations: int = 12, flat_threshold_pct: float = 0.0) -> None:
        if horizon_observations <= 0:
            raise ValueError("Performance horizon must be greater than zero.")
        if flat_threshold_pct < 0:
            raise ValueError("Flat threshold cannot be negative.")
        self.horizon_observations = horizon_observations
        self.flat_threshold_pct = flat_threshold_pct

    def evaluate(self, observations: list[dict]) -> list[CryptoAgentPerformanceLedgerRow]:
        observations_by_symbol: dict[str, list[dict]] = {}
        for observation in observations:
            observations_by_symbol.setdefault(str(observation["symbol"]), []).append(observation)
        for rows in observations_by_symbol.values():
            rows.sort(key=lambda row: datetime.fromisoformat(str(row["captured_at"])))

        ledger = []
        for symbol_rows in observations_by_symbol.values():
            for index, observation in enumerate(symbol_rows):
                outcome_index = index + self.horizon_observations
                outcome = symbol_rows[outcome_index] if outcome_index < len(symbol_rows) else None
                for signal in observation.get("advisory_signals", []):
                    ledger.append(self._evaluate_signal(observation, signal, outcome))
        return ledger

    def _evaluate_signal(
        self,
        observation: dict,
        signal: dict,
        outcome: dict | None,
    ) -> CryptoAgentPerformanceLedgerRow:
        role = signal.get("role")
        explicit_direction = signal.get("direction")
        direction = (
            str(explicit_direction)
            if role in {"directional", "confirmatory"}
            and explicit_direction in {"bullish", "bearish"}
            else None
            if role is not None
            else _DIRECTION_BY_OPINION.get(str(signal["opinion"]))
        )
        reference_mark_price = _mark_price(observation)
        outcome_mark_price = _mark_price(outcome) if outcome else None
        return_pct = (
            ((outcome_mark_price - reference_mark_price) / reference_mark_price) * 100
            if reference_mark_price and outcome_mark_price is not None
            else None
        )
        if direction is None:
            evaluation_status = "unscored_non_directional"
            correct = None
        elif reference_mark_price is None:
            evaluation_status = "unscored_missing_reference_price"
            correct = None
        elif outcome is None:
            evaluation_status = "unscored_pending_horizon"
            correct = None
        elif outcome_mark_price is None:
            evaluation_status = "unscored_missing_outcome_price"
            correct = None
        else:
            evaluation_status = "scored"
            correct = (
                return_pct > self.flat_threshold_pct
                if direction == "bullish"
                else return_pct < -self.flat_threshold_pct
            )
        return CryptoAgentPerformanceLedgerRow(
            captured_at=str(observation["captured_at"]),
            symbol=str(observation["symbol"]),
            agent_name=str(signal["agent_name"]),
            opinion=str(signal["opinion"]),
            confidence=float(signal["confidence"]),
            data_status=str(signal["data_status"]),
            direction=direction,
            reference_mark_price=reference_mark_price,
            outcome_at=str(outcome["captured_at"]) if outcome else None,
            outcome_mark_price=outcome_mark_price,
            return_pct=round(return_pct, 6) if return_pct is not None else None,
            evaluation_status=evaluation_status,
            correct=correct,
        )


class JsonlCryptoAgentPerformanceLedgerStore:
    def __init__(self, file_path: str) -> None:
        self.file_path = Path(file_path)

    def replace(self, rows: list[CryptoAgentPerformanceLedgerRow]) -> None:
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = self.file_path.with_suffix(self.file_path.suffix + ".tmp")
        with temp_path.open("w", encoding="utf-8") as ledger_file:
            for row in rows:
                ledger_file.write(json.dumps(row.to_dict(), sort_keys=True) + "\n")
        for attempt in range(5):
            try:
                temp_path.replace(self.file_path)
                break
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(0.1)

    def read_all(self) -> list[CryptoAgentPerformanceLedgerRow]:
        if not self.file_path.exists():
            return []
        with self.file_path.open("r", encoding="utf-8") as ledger_file:
            return [
                CryptoAgentPerformanceLedgerRow(**json.loads(line))
                for line in ledger_file
                if line.strip()
            ]


def summarize_crypto_agent_performance(
    rows: list[CryptoAgentPerformanceLedgerRow],
) -> dict[str, Any]:
    return {
        "ledger_rows": len(rows),
        "scored_rows": sum(row.evaluation_status == "scored" for row in rows),
        "pending_rows": sum(row.evaluation_status == "unscored_pending_horizon" for row in rows),
        "agents": _summaries(rows, lambda row: row.agent_name),
        "symbols": _summaries(rows, lambda row: row.symbol),
    }


def _summaries(rows: list[CryptoAgentPerformanceLedgerRow], key) -> dict[str, Any]:
    grouped: dict[str, list[CryptoAgentPerformanceLedgerRow]] = {}
    for row in rows:
        grouped.setdefault(key(row), []).append(row)
    return {
        name: {
            "observations": len(group),
            "scored": len(scored),
            "correct": sum(row.correct is True for row in scored),
            "accuracy_pct": (
                round((sum(row.correct is True for row in scored) / len(scored)) * 100, 2)
                if scored
                else None
            ),
        }
        for name, group in sorted(grouped.items())
        if (scored := [row for row in group if row.evaluation_status == "scored"])
    }


def _mark_price(observation: dict | None) -> float | None:
    if not observation:
        return None
    value = observation.get("features", {}).get("mark_price")
    return float(value) if value is not None else None
