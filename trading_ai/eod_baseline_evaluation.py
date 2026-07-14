from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import datetime
import json
from pathlib import Path


@dataclass(frozen=True)
class EodBaselineEvaluationReport:
    report_file: str
    train_rows: int
    validation_rows: int
    test_rows: int
    majority_direction: str
    validation_majority_accuracy: float | None
    test_majority_accuracy: float | None
    validation_momentum_accuracy: float | None
    test_momentum_accuracy: float | None


def evaluate_eod_baselines(*, dataset_file: str, report_file: str) -> EodBaselineEvaluationReport:
    rows = _read_rows(dataset_file)
    partitions = {
        name: [row for row in rows if row["partition"] == name]
        for name in ("train", "validation", "test")
    }
    majority = _majority_direction(partitions["train"])
    metrics = {
        "majority": {
            name: _accuracy(partition, lambda _: majority)
            for name, partition in partitions.items()
        },
        "momentum_sign": {
            name: _accuracy(partition, _momentum_prediction)
            for name, partition in partitions.items()
        },
    }
    payload = {
        "created_at": datetime.now().isoformat(),
        "dataset_file": dataset_file,
        "policy": "read-only benchmark; cannot alter agent decisions or execution",
        "majority_direction": majority,
        "partition_rows": {name: len(values) for name, values in partitions.items()},
        "metrics": metrics,
        "promotion_rule": (
            "A fitted model must beat both majority and momentum-sign baselines "
            "on validation and untouched test data after costs."
        ),
    }
    path = Path(report_file)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    return EodBaselineEvaluationReport(
        report_file=report_file,
        train_rows=len(partitions["train"]),
        validation_rows=len(partitions["validation"]),
        test_rows=len(partitions["test"]),
        majority_direction=majority,
        validation_majority_accuracy=metrics["majority"]["validation"],
        test_majority_accuracy=metrics["majority"]["test"],
        validation_momentum_accuracy=metrics["momentum_sign"]["validation"],
        test_momentum_accuracy=metrics["momentum_sign"]["test"],
    )


def _read_rows(file_path: str) -> list[dict]:
    path = Path(file_path)
    if not path.exists():
        return []
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _majority_direction(rows: list[dict]) -> str:
    counts = Counter(row["future_direction"] for row in rows)
    if not counts:
        return "flat"
    return min(counts, key=lambda value: (-counts[value], value))


def _momentum_prediction(row: dict) -> str:
    value = row.get("return_1d_pct")
    return "up" if value and value > 0 else "down" if value and value < 0 else "flat"


def _accuracy(rows: list[dict], predictor) -> float | None:
    if not rows:
        return None
    correct = sum(predictor(row) == row["future_direction"] for row in rows)
    return round((correct / len(rows)) * 100, 4)
