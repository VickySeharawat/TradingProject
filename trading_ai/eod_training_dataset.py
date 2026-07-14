from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import hashlib
import json
from pathlib import Path

from trading_ai.data_engine.indian_market_data import (
    JsonlOhlcCandleStore,
    JsonlOptionChainStore,
)


@dataclass(frozen=True)
class EodTrainingDatasetReport:
    output_file: str
    manifest_file: str
    labeled_rows: int
    warmup_rows: int
    pending_rows: int
    train_rows: int
    validation_rows: int
    test_rows: int


def build_eod_training_dataset(
    *,
    equity_candle_file: str,
    option_chain_file: str,
    output_file: str,
    manifest_file: str,
    label_horizon_sessions: int = 5,
    cost_threshold_pct: float = 0.10,
) -> EodTrainingDatasetReport:
    if label_horizon_sessions <= 0:
        raise ValueError("Training label horizon must be greater than zero.")
    if cost_threshold_pct < 0:
        raise ValueError("Training cost threshold cannot be negative.")
    series = _equity_series(equity_candle_file)
    series.update(_index_series(option_chain_file))
    labeled = []
    warmup = 0
    pending = 0
    for (asset_type, symbol), observations in sorted(series.items()):
        observations.sort(key=lambda row: row["date"])
        for index, observation in enumerate(observations):
            if index == 0:
                warmup += 1
                continue
            outcome_index = index + label_horizon_sessions
            if outcome_index >= len(observations):
                pending += 1
                continue
            prior = observations[index - 1]
            prior_window = observations[max(0, index - 20) : index]
            future = observations[outcome_index]
            row = {
                "schema_version": 1,
                "asset_type": asset_type,
                "symbol": symbol,
                "observation_date": observation["date"],
                "close": observation["close"],
                "return_1d_pct": _pct(observation["close"], prior["close"]),
                "return_5d_pct": (
                    _pct(observation["close"], observations[index - 5]["close"])
                    if index >= 5
                    else None
                ),
                "range_pct": observation.get("range_pct"),
                "volume": observation.get("volume"),
                "volume_vs_prior_20_avg": _ratio_to_average(
                    observation.get("volume"),
                    [item.get("volume") for item in prior_window],
                ),
                "market_regime": _market_regime(
                    return_5d=(
                        _pct(observation["close"], observations[index - 5]["close"])
                        if index >= 5
                        else None
                    ),
                    range_pct=observation.get("range_pct"),
                ),
                "pcr": observation.get("pcr"),
                "call_oi": observation.get("call_oi"),
                "put_oi": observation.get("put_oi"),
                "call_volume": observation.get("call_volume"),
                "put_volume": observation.get("put_volume"),
                "label_horizon_sessions": label_horizon_sessions,
                "cost_threshold_pct": cost_threshold_pct,
                "future_return_pct": _pct(future["close"], observation["close"]),
                "future_direction": _direction(
                    future["close"],
                    observation["close"],
                    cost_threshold_pct,
                ),
            }
            labeled.append(row)

    _assign_partitions(labeled)
    _replace_jsonl(output_file, labeled)
    counts = {
        name: sum(row["partition"] == name for row in labeled)
        for name in ("train", "validation", "test")
    }
    manifest = {
        "schema_version": 1,
        "created_at": datetime.now().isoformat(),
        "label_horizon_sessions": label_horizon_sessions,
        "cost_threshold_pct": cost_threshold_pct,
        "split_policy": "chronological unique observation dates: 70% train, 15% validation, 15% test",
        "leakage_policy": "features use current and prior EOD observations only; labels use future sessions",
        "source_files": {
            "equity_candles": _source_descriptor(equity_candle_file),
            "index_option_chains": _source_descriptor(option_chain_file),
        },
        "labeled_rows": len(labeled),
        "warmup_rows": warmup,
        "pending_rows": pending,
        "partition_rows": counts,
    }
    manifest_path = Path(manifest_file)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8")
    return EodTrainingDatasetReport(
        output_file=output_file,
        manifest_file=manifest_file,
        labeled_rows=len(labeled),
        warmup_rows=warmup,
        pending_rows=pending,
        train_rows=counts["train"],
        validation_rows=counts["validation"],
        test_rows=counts["test"],
    )


def _equity_series(file_path: str) -> dict[tuple[str, str], list[dict]]:
    result: dict[tuple[str, str], list[dict]] = {}
    for candle in JsonlOhlcCandleStore(file_path).read_all():
        result.setdefault(("equity", candle.symbol), []).append(
            {
                "date": candle.interval_start.date().isoformat(),
                "close": candle.close,
                "range_pct": (
                    ((candle.high - candle.low) / candle.close) * 100
                    if candle.close
                    else None
                ),
                "volume": candle.volume_delta,
            }
        )
    return result


def _index_series(file_path: str) -> dict[tuple[str, str], list[dict]]:
    nearest: dict[tuple[str, str], object] = {}
    for capture in JsonlOptionChainStore(file_path).read_all():
        snapshot = capture.snapshot
        date_key = capture.captured_at.date().isoformat()
        key = (snapshot.underlying, date_key)
        previous = nearest.get(key)
        if previous is None or snapshot.expiry < previous.snapshot.expiry:
            nearest[key] = capture
    result: dict[tuple[str, str], list[dict]] = {}
    for (symbol, date_key), capture in nearest.items():
        snapshot = capture.snapshot
        result.setdefault(("index_derivative", symbol), []).append(
            {
                "date": date_key,
                "close": snapshot.spot_price,
                "range_pct": None,
                "volume": sum(snapshot.call_volume.values()) + sum(snapshot.put_volume.values()),
                "pcr": snapshot.pcr,
                "call_oi": sum(snapshot.call_oi.values()),
                "put_oi": sum(snapshot.put_oi.values()),
                "call_volume": sum(snapshot.call_volume.values()),
                "put_volume": sum(snapshot.put_volume.values()),
            }
        )
    return result


def _assign_partitions(rows: list[dict]) -> None:
    dates = sorted({row["observation_date"] for row in rows})
    if not dates:
        return
    train_end = max(1, int(len(dates) * 0.70))
    validation_end = max(train_end, int(len(dates) * 0.85))
    for row in rows:
        index = dates.index(row["observation_date"])
        row["partition"] = (
            "train"
            if index < train_end
            else "validation"
            if index < validation_end
            else "test"
        )


def _ratio_to_average(value: int | None, history: list[int | None]) -> float | None:
    available = [item for item in history if item is not None]
    average = sum(available) / len(available) if available else 0
    return value / average if value is not None and average else None


def _pct(later: float, earlier: float) -> float | None:
    return ((later - earlier) / earlier) * 100 if earlier else None


def _direction(later: float, earlier: float, threshold_pct: float) -> str:
    movement = _pct(later, earlier) or 0.0
    return "up" if movement > threshold_pct else "down" if movement < -threshold_pct else "flat"


def _market_regime(*, return_5d: float | None, range_pct: float | None) -> str:
    if range_pct is not None and range_pct >= 3.0:
        return "high_volatility"
    if return_5d is not None and return_5d >= 1.0:
        return "bullish"
    if return_5d is not None and return_5d <= -1.0:
        return "bearish"
    return "range_or_transition"


def _source_descriptor(file_path: str) -> dict:
    path = Path(file_path)
    if not path.exists():
        return {"file": file_path, "sha256": None, "bytes": 0}
    payload = path.read_bytes()
    return {
        "file": file_path,
        "sha256": hashlib.sha256(payload).hexdigest(),
        "bytes": len(payload),
    }


def _replace_jsonl(file_path: str, rows: list[dict]) -> None:
    path = Path(file_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8") as output:
        for row in rows:
            output.write(json.dumps(row, sort_keys=True) + "\n")
    temporary.replace(path)
