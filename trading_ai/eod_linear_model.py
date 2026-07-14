from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import json
import math
from pathlib import Path
from statistics import median


FEATURES = (
    "return_1d_pct",
    "return_5d_pct",
    "range_pct",
    "volume_vs_prior_20_avg",
    "pcr",
    "call_oi",
    "put_oi",
    "call_volume",
    "put_volume",
)
CLASSES = ("down", "flat", "up")


@dataclass(frozen=True)
class EodLinearModelReport:
    model_file: str
    train_rows: int
    validation_rows: int
    test_rows: int
    validation_accuracy: float | None
    test_accuracy: float | None
    promoted: bool


def train_eod_linear_model(
    *,
    dataset_file: str,
    baseline_report_file: str,
    model_file: str,
    epochs: int = 40,
    learning_rate: float = 0.05,
) -> EodLinearModelReport:
    if epochs <= 0 or learning_rate <= 0:
        raise ValueError("Linear-model epochs and learning rate must be greater than zero.")
    rows = _read_rows(dataset_file)
    train = [row for row in rows if row["partition"] == "train"]
    validation = [row for row in rows if row["partition"] == "validation"]
    test = [row for row in rows if row["partition"] == "test"]
    if not train:
        return _write_unavailable(model_file, len(validation), len(test))

    medians = {
        name: median(
            float(row[name])
            for row in train
            if row.get(name) is not None
        )
        if any(row.get(name) is not None for row in train)
        else 0.0
        for name in FEATURES
    }
    means, scales = _scaler(train, medians)
    weights = [[0.0 for _ in FEATURES] for _ in CLASSES]
    biases = [0.0 for _ in CLASSES]
    encoded = [(_vector(row, medians, means, scales), CLASSES.index(row["future_direction"])) for row in train]
    for _ in range(epochs):
        weight_gradients = [[0.0 for _ in FEATURES] for _ in CLASSES]
        bias_gradients = [0.0 for _ in CLASSES]
        for vector, target in encoded:
            probabilities = _probabilities(vector, weights, biases)
            for class_index in range(len(CLASSES)):
                error = probabilities[class_index] - (1.0 if class_index == target else 0.0)
                bias_gradients[class_index] += error
                for feature_index, value in enumerate(vector):
                    weight_gradients[class_index][feature_index] += error * value
        factor = learning_rate / len(encoded)
        for class_index in range(len(CLASSES)):
            biases[class_index] -= factor * bias_gradients[class_index]
            for feature_index in range(len(FEATURES)):
                weights[class_index][feature_index] -= (
                    factor * weight_gradients[class_index][feature_index]
                )

    validation_accuracy = _accuracy(validation, medians, means, scales, weights, biases)
    test_accuracy = _accuracy(test, medians, means, scales, weights, biases)
    baseline = _read_json(baseline_report_file)
    validation_floor = max(
        value
        for value in (
            baseline.get("metrics", {}).get("majority", {}).get("validation"),
            baseline.get("metrics", {}).get("momentum_sign", {}).get("validation"),
        )
        if value is not None
    )
    test_floor = max(
        value
        for value in (
            baseline.get("metrics", {}).get("majority", {}).get("test"),
            baseline.get("metrics", {}).get("momentum_sign", {}).get("test"),
        )
        if value is not None
    )
    promoted = bool(
        validation_accuracy is not None
        and test_accuracy is not None
        and validation_accuracy > validation_floor
        and test_accuracy > test_floor
    )
    payload = {
        "schema_version": 1,
        "created_at": datetime.now().isoformat(),
        "model_type": "multinomial_linear_softmax",
        "status": "advisory_candidate" if promoted else "research_only",
        "decision_influence": False,
        "features": list(FEATURES),
        "classes": list(CLASSES),
        "imputation_medians": medians,
        "standardization_means": means,
        "standardization_scales": scales,
        "weights": weights,
        "biases": biases,
        "training": {"epochs": epochs, "learning_rate": learning_rate},
        "rows": {"train": len(train), "validation": len(validation), "test": len(test)},
        "accuracy": {"validation": validation_accuracy, "test": test_accuracy},
        "baseline_floor": {"validation": validation_floor, "test": test_floor},
        "promotion_gate_passed": promoted,
        "execution_enabled": False,
    }
    path = Path(model_file)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    return EodLinearModelReport(
        model_file=model_file,
        train_rows=len(train),
        validation_rows=len(validation),
        test_rows=len(test),
        validation_accuracy=validation_accuracy,
        test_accuracy=test_accuracy,
        promoted=promoted,
    )


def _scaler(rows: list[dict], medians: dict[str, float]) -> tuple[dict, dict]:
    means = {}
    scales = {}
    for name in FEATURES:
        values = [_transform(name, row.get(name), medians[name]) for row in rows]
        mean = sum(values) / len(values)
        variance = sum((value - mean) ** 2 for value in values) / len(values)
        means[name] = mean
        scales[name] = math.sqrt(variance) or 1.0
    return means, scales


def _vector(row: dict, medians: dict, means: dict, scales: dict) -> list[float]:
    return [
        (_transform(name, row.get(name), medians[name]) - means[name]) / scales[name]
        for name in FEATURES
    ]


def _transform(name: str, value, fallback: float) -> float:
    numeric = float(value) if value is not None else fallback
    return math.log1p(max(0.0, numeric)) if name in {
        "call_oi", "put_oi", "call_volume", "put_volume"
    } else numeric


def _probabilities(vector: list[float], weights: list[list[float]], biases: list[float]) -> list[float]:
    scores = [
        bias + sum(weight * value for weight, value in zip(class_weights, vector))
        for class_weights, bias in zip(weights, biases)
    ]
    maximum = max(scores)
    exponentials = [math.exp(score - maximum) for score in scores]
    total = sum(exponentials)
    return [value / total for value in exponentials]


def _accuracy(rows, medians, means, scales, weights, biases) -> float | None:
    if not rows:
        return None
    correct = 0
    for row in rows:
        probabilities = _probabilities(_vector(row, medians, means, scales), weights, biases)
        predicted = CLASSES[max(range(len(CLASSES)), key=probabilities.__getitem__)]
        correct += predicted == row["future_direction"]
    return round((correct / len(rows)) * 100, 4)


def _read_rows(file_path: str) -> list[dict]:
    path = Path(file_path)
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ] if path.exists() else []


def _read_json(file_path: str) -> dict:
    path = Path(file_path)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"metrics": {}}


def _write_unavailable(model_file: str, validation_rows: int, test_rows: int) -> EodLinearModelReport:
    path = Path(model_file)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "status": "insufficient_training_rows",
                "decision_influence": False,
                "execution_enabled": False,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return EodLinearModelReport(
        model_file=model_file,
        train_rows=0,
        validation_rows=validation_rows,
        test_rows=test_rows,
        validation_accuracy=None,
        test_accuracy=None,
        promoted=False,
    )
