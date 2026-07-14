from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import datetime
import json
from pathlib import Path
from statistics import median

from trading_ai.eod_linear_model import (
    CLASSES,
    FEATURES,
    _probabilities,
    _scaler,
    _vector,
)


@dataclass(frozen=True)
class EodWalkForwardReport:
    report_file: str
    folds: int
    scored_rows: int
    model_accuracy: float | None
    momentum_accuracy: float | None
    majority_accuracy: float | None
    promotion_gate_passed: bool


def evaluate_eod_walk_forward(
    *,
    dataset_file: str,
    report_file: str,
    minimum_train_dates: int = 60,
    test_window_dates: int = 20,
    epochs: int = 5,
    learning_rate: float = 0.05,
    max_train_rows: int = 100_000,
) -> EodWalkForwardReport:
    if minimum_train_dates <= 0 or test_window_dates <= 0 or max_train_rows <= 0:
        raise ValueError("Walk-forward date windows must be greater than zero.")
    rows = _read_rows(dataset_file)
    dates = sorted({row["observation_date"] for row in rows})
    fold_reports = []
    scored = []
    for start in range(minimum_train_dates, len(dates), test_window_dates):
        train_dates = set(dates[:start])
        test_dates = set(dates[start : start + test_window_dates])
        if not test_dates:
            continue
        train = [row for row in rows if row["observation_date"] in train_dates]
        test = [row for row in rows if row["observation_date"] in test_dates]
        if not train or not test:
            continue
        training_sample = _bounded_sample(train, max_train_rows)
        model = _fit(training_sample, epochs=epochs, learning_rate=learning_rate)
        majority = _majority(train)
        fold_scored = []
        for row in test:
            model_prediction = _predict(row, model)
            momentum_prediction = _momentum(row)
            actual = row["future_direction"]
            result = {
                "observation_date": row["observation_date"],
                "symbol": row["symbol"],
                "asset_type": row["asset_type"],
                "regime": row.get("market_regime") or "unknown",
                "actual": actual,
                "model_correct": model_prediction == actual,
                "momentum_correct": momentum_prediction == actual,
                "majority_correct": majority == actual,
            }
            fold_scored.append(result)
            scored.append(result)
        fold_reports.append(
            {
                "fold": len(fold_reports) + 1,
                "train_from": dates[0],
                "train_to": dates[start - 1],
                "test_from": min(test_dates),
                "test_to": max(test_dates),
                "train_rows": len(train),
                "fitted_rows": len(training_sample),
                "test_rows": len(test),
                "accuracy": _accuracy_summary(fold_scored),
            }
        )
    overall = _accuracy_summary(scored)
    by_regime = {
        regime: _accuracy_summary([row for row in scored if row["regime"] == regime])
        for regime in sorted({row["regime"] for row in scored})
    }
    promotion = bool(
        scored
        and overall["model"] > overall["momentum"]
        and overall["model"] > overall["majority"]
        and all(
            metrics["model"] >= max(metrics["momentum"], metrics["majority"])
            for metrics in by_regime.values()
            if metrics["rows"] >= 20
        )
    )
    payload = {
        "schema_version": 1,
        "created_at": datetime.now().isoformat(),
        "dataset_file": dataset_file,
        "policy": "expanding-window research evaluation; no decision or execution influence",
        "training_cap_rows": max_train_rows,
        "folds": fold_reports,
        "overall": overall,
        "by_regime": by_regime,
        "promotion_gate_passed": promotion,
        "decision_influence": False,
        "execution_enabled": False,
    }
    path = Path(report_file)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    return EodWalkForwardReport(
        report_file=report_file,
        folds=len(fold_reports),
        scored_rows=len(scored),
        model_accuracy=overall["model"] if scored else None,
        momentum_accuracy=overall["momentum"] if scored else None,
        majority_accuracy=overall["majority"] if scored else None,
        promotion_gate_passed=promotion,
    )


def _fit(rows: list[dict], *, epochs: int, learning_rate: float) -> dict:
    medians = {
        name: median(float(row[name]) for row in rows if row.get(name) is not None)
        if any(row.get(name) is not None for row in rows)
        else 0.0
        for name in FEATURES
    }
    means, scales = _scaler(rows, medians)
    weights = [[0.0 for _ in FEATURES] for _ in CLASSES]
    biases = [0.0 for _ in CLASSES]
    encoded = [
        (_vector(row, medians, means, scales), CLASSES.index(row["future_direction"]))
        for row in rows
    ]
    for _ in range(epochs):
        weight_gradients = [[0.0 for _ in FEATURES] for _ in CLASSES]
        bias_gradients = [0.0 for _ in CLASSES]
        for vector, target in encoded:
            probabilities = _probabilities(vector, weights, biases)
            for class_index in range(len(CLASSES)):
                error = probabilities[class_index] - (class_index == target)
                bias_gradients[class_index] += error
                for feature_index, value in enumerate(vector):
                    weight_gradients[class_index][feature_index] += error * value
        factor = learning_rate / len(encoded)
        for class_index in range(len(CLASSES)):
            biases[class_index] -= factor * bias_gradients[class_index]
            for feature_index in range(len(FEATURES)):
                weights[class_index][feature_index] -= factor * weight_gradients[class_index][feature_index]
    return {
        "medians": medians,
        "means": means,
        "scales": scales,
        "weights": weights,
        "biases": biases,
    }


def _predict(row: dict, model: dict) -> str:
    probabilities = _probabilities(
        _vector(row, model["medians"], model["means"], model["scales"]),
        model["weights"],
        model["biases"],
    )
    return CLASSES[max(range(len(CLASSES)), key=probabilities.__getitem__)]


def _majority(rows: list[dict]) -> str:
    counts = Counter(row["future_direction"] for row in rows)
    return min(counts, key=lambda value: (-counts[value], value))


def _momentum(row: dict) -> str:
    value = row.get("return_1d_pct")
    return "up" if value and value > 0 else "down" if value and value < 0 else "flat"


def _accuracy_summary(rows: list[dict]) -> dict:
    if not rows:
        return {"rows": 0, "model": None, "momentum": None, "majority": None}
    return {
        "rows": len(rows),
        "model": round(sum(row["model_correct"] for row in rows) / len(rows) * 100, 4),
        "momentum": round(sum(row["momentum_correct"] for row in rows) / len(rows) * 100, 4),
        "majority": round(sum(row["majority_correct"] for row in rows) / len(rows) * 100, 4),
    }


def _read_rows(file_path: str) -> list[dict]:
    path = Path(file_path)
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ] if path.exists() else []


def _bounded_sample(rows: list[dict], limit: int) -> list[dict]:
    ordered = sorted(
        rows,
        key=lambda row: (
            row["observation_date"],
            row.get("asset_type", ""),
            row.get("symbol", ""),
        ),
    )
    if len(ordered) <= limit:
        return ordered
    step = len(ordered) / limit
    return [ordered[int(index * step)] for index in range(limit)]
