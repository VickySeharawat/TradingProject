from __future__ import annotations

import json
from pathlib import Path

from trading_ai.eod_baseline_evaluation import evaluate_eod_baselines


def test_evaluates_train_derived_baselines(tmp_path: Path) -> None:
    rows = [
        {"partition": "train", "future_direction": "up", "return_1d_pct": 1},
        {"partition": "train", "future_direction": "up", "return_1d_pct": -1},
        {"partition": "train", "future_direction": "down", "return_1d_pct": -1},
        {"partition": "validation", "future_direction": "up", "return_1d_pct": 1},
        {"partition": "test", "future_direction": "down", "return_1d_pct": -1},
    ]
    dataset = tmp_path / "dataset.jsonl"
    dataset.write_text(
        "".join(json.dumps(row) + "\n" for row in rows),
        encoding="utf-8",
    )
    report_path = tmp_path / "report.json"

    report = evaluate_eod_baselines(
        dataset_file=str(dataset),
        report_file=str(report_path),
    )

    assert report.majority_direction == "up"
    assert report.validation_majority_accuracy == 100
    assert report.test_majority_accuracy == 0
    assert report.test_momentum_accuracy == 100
    assert json.loads(report_path.read_text(encoding="utf-8"))["policy"].startswith("read-only")
