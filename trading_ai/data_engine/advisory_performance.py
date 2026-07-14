from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
import json
from pathlib import Path
from typing import Any

from trading_ai.data_engine.indian_market_data import OhlcCandle


_DIRECTION_BY_OPINION = {
    "technical_trend_bullish": "bullish",
    "technical_trend_bearish": "bearish",
    "bullish_trend_regime": "bullish",
    "bearish_trend_regime": "bearish",
    "price_above_cpr": "bullish",
    "price_below_cpr": "bearish",
    "put_oi_building_faster": "bullish",
    "call_oi_building_faster": "bearish",
    "put_oi_dominant": "bullish",
    "call_oi_dominant": "bearish",
    "bid_depth_dominant": "bullish",
    "ask_depth_dominant": "bearish",
    "quant_factors_bullish": "bullish",
    "quant_factors_bearish": "bearish",
    "strong_bullish_candle_body": "bullish",
    "strong_bearish_candle_body": "bearish",
    "bullish_lower_wick_rejection": "bullish",
    "bearish_upper_wick_rejection": "bearish",
    "bullish_range_breakout": "bullish",
    "bearish_range_breakout": "bearish",
    "confirmed_swing_low": "bullish",
    "confirmed_swing_high": "bearish",
    "bullish_lower_liquidity_sweep": "bullish",
    "bearish_upper_liquidity_sweep": "bearish",
}


@dataclass(frozen=True)
class AgentPerformanceLedgerRow:
    captured_at: str
    symbol: str
    regime: str
    agent_name: str
    opinion: str
    confidence: float
    data_status: str
    direction: str | None
    reference_candle_at: str | None
    reference_close: float | None
    outcome_candle_at: str | None
    outcome_close: float | None
    return_pct: float | None
    evaluation_status: str
    correct: bool | None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class AdvisoryPerformanceEvaluator:
    def __init__(self, *, horizon_candles: int = 5, flat_threshold_pct: float = 0.0) -> None:
        if horizon_candles <= 0:
            raise ValueError("Performance horizon must be greater than zero.")
        if flat_threshold_pct < 0:
            raise ValueError("Flat threshold cannot be negative.")
        self.horizon_candles = horizon_candles
        self.flat_threshold_pct = flat_threshold_pct

    def evaluate(
        self,
        observations: list[dict],
        candles: list[OhlcCandle],
    ) -> list[AgentPerformanceLedgerRow]:
        candles_by_symbol: dict[str, list[OhlcCandle]] = {}
        for candle in candles:
            candles_by_symbol.setdefault(candle.symbol, []).append(candle)
        for rows in candles_by_symbol.values():
            rows.sort(key=lambda row: row.interval_start)

        ledger = []
        for observation in observations:
            captured_at = datetime.fromisoformat(observation["captured_at"])
            symbol = str(observation["symbol"])
            symbol_candles = candles_by_symbol.get(symbol, [])
            reference_index = _reference_index(symbol_candles, captured_at)
            for signal in observation.get("advisory_signals", []):
                ledger.append(
                    self._evaluate_signal(
                        observation=observation,
                        signal=signal,
                        symbol_candles=symbol_candles,
                        reference_index=reference_index,
                    )
                )
        return ledger

    def _evaluate_signal(
        self,
        *,
        observation: dict,
        signal: dict,
        symbol_candles: list[OhlcCandle],
        reference_index: int | None,
    ) -> AgentPerformanceLedgerRow:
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
        reference = symbol_candles[reference_index] if reference_index is not None else None
        outcome_index = reference_index + self.horizon_candles if reference_index is not None else None
        outcome = (
            symbol_candles[outcome_index]
            if outcome_index is not None and outcome_index < len(symbol_candles)
            else None
        )
        return_pct = (
            ((outcome.close - reference.close) / reference.close) * 100
            if reference is not None and outcome is not None and reference.close
            else None
        )
        if direction is None:
            evaluation_status = "unscored_non_directional"
            correct = None
        elif reference is None:
            evaluation_status = "unscored_missing_reference_candle"
            correct = None
        elif outcome is None:
            evaluation_status = "unscored_pending_horizon"
            correct = None
        else:
            evaluation_status = "scored"
            correct = (
                return_pct > self.flat_threshold_pct
                if direction == "bullish"
                else return_pct < -self.flat_threshold_pct
            )
        return AgentPerformanceLedgerRow(
            captured_at=str(observation["captured_at"]),
            symbol=str(observation["symbol"]),
            regime=str(observation.get("features", {}).get("regime_hint") or "unknown"),
            agent_name=str(signal["agent_name"]),
            opinion=str(signal["opinion"]),
            confidence=float(signal["confidence"]),
            data_status=str(signal["data_status"]),
            direction=direction,
            reference_candle_at=reference.interval_start.isoformat() if reference else None,
            reference_close=reference.close if reference else None,
            outcome_candle_at=outcome.interval_start.isoformat() if outcome else None,
            outcome_close=outcome.close if outcome else None,
            return_pct=round(return_pct, 6) if return_pct is not None else None,
            evaluation_status=evaluation_status,
            correct=correct,
        )


class JsonlAgentPerformanceLedgerStore:
    def __init__(self, file_path: str) -> None:
        self.file_path = Path(file_path)

    def replace(self, rows: list[AgentPerformanceLedgerRow]) -> None:
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        with self.file_path.open("w", encoding="utf-8") as ledger_file:
            for row in rows:
                ledger_file.write(json.dumps(row.to_dict(), sort_keys=True) + "\n")

    def read_all(self) -> list[AgentPerformanceLedgerRow]:
        if not self.file_path.exists():
            return []
        with self.file_path.open("r", encoding="utf-8") as ledger_file:
            return [
                AgentPerformanceLedgerRow(**json.loads(line))
                for line in ledger_file
                if line.strip()
            ]


def summarize_agent_performance(rows: list[AgentPerformanceLedgerRow]) -> dict[str, Any]:
    return {
        "ledger_rows": len(rows),
        "scored_rows": sum(row.evaluation_status == "scored" for row in rows),
        "pending_rows": sum(row.evaluation_status == "unscored_pending_horizon" for row in rows),
        "agents": _summaries(rows, lambda row: row.agent_name),
        "symbols": _summaries(rows, lambda row: row.symbol),
        "regimes": _summaries(rows, lambda row: row.regime),
    }


def _summaries(rows: list[AgentPerformanceLedgerRow], key) -> dict[str, Any]:
    grouped: dict[str, list[AgentPerformanceLedgerRow]] = {}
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


def _reference_index(candles: list[OhlcCandle], captured_at: datetime) -> int | None:
    eligible = [
        index
        for index, candle in enumerate(candles)
        if candle.interval_start <= captured_at
    ]
    return eligible[-1] if eligible else None
