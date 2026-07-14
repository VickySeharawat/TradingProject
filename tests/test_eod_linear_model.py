from __future__ import annotations

import json
from pathlib import Path

from trading_ai.eod_linear_model import train_eod_linear_model


def test_trains_advisory_only_model(tmp_path: Path) -> None:
    rows = []
    for partition, count in (("train", 60), ("validation", 20), ("test", 20)):
        for index in range(count):
            up = index % 2 == 0
            rows.append(
                {
                    "partition": partition,
                    "future_direction": "up" if up else "down",
                    "return_1d_pct": 2 if up else -2,
                    "return_5d_pct": 1 if up else -1,
                    "range_pct": 1,
                    "volume_vs_prior_20_avg": 1,
                    "pcr": None,
                    "call_oi": None,
                    "put_oi": None,
                    "call_volume": None,
                    "put_volume": None,
                }
            )
    dataset = tmp_path / "dataset.jsonl"
    dataset.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    baseline = tmp_path / "baseline.json"
    baseline.write_text(
        json.dumps(
            {
                "metrics": {
                    "majority": {"validation": 50, "test": 50},
                    "momentum_sign": {"validation": 50, "test": 50},
                }
            }
        ),
        encoding="utf-8",
    )
    model = tmp_path / "model.json"

    report = train_eod_linear_model(
        dataset_file=str(dataset),
        baseline_report_file=str(baseline),
        model_file=str(model),
        epochs=20,
    )

    assert report.validation_accuracy == 100
    assert report.test_accuracy == 100
    assert report.promoted is True
    payload = json.loads(model.read_text(encoding="utf-8"))
    assert payload["decision_influence"] is False
    assert payload["execution_enabled"] is False
