from __future__ import annotations

from datetime import date, timedelta
import json
from pathlib import Path

from trading_ai.eod_walk_forward import evaluate_eod_walk_forward


def test_expanding_walk_forward_scores_regimes_without_influence(tmp_path: Path) -> None:
    rows = []
    start = date(2026, 1, 1)
    for day in range(12):
        for symbol in ("A", "B"):
            up = day % 2 == 0
            rows.append(
                {
                    "observation_date": (start + timedelta(days=day)).isoformat(),
                    "symbol": symbol,
                    "asset_type": "equity",
                    "market_regime": "bullish" if up else "bearish",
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
    report_file = tmp_path / "walk.json"

    report = evaluate_eod_walk_forward(
        dataset_file=str(dataset),
        report_file=str(report_file),
        minimum_train_dates=6,
        test_window_dates=2,
        epochs=10,
    )

    assert report.folds == 3
    assert report.scored_rows == 12
    payload = json.loads(report_file.read_text(encoding="utf-8"))
    assert set(payload["by_regime"]) == {"bearish", "bullish"}
    assert payload["decision_influence"] is False
    assert payload["execution_enabled"] is False


def test_training_sample_is_bounded_and_deterministic() -> None:
    from trading_ai.eod_walk_forward import _bounded_sample

    rows = [
        {"observation_date": f"2026-01-{index + 1:02d}", "symbol": "A"}
        for index in range(10)
    ]

    assert _bounded_sample(rows, 3) == _bounded_sample(list(reversed(rows)), 3)
    assert len(_bounded_sample(rows, 3)) == 3


def test_promotion_requires_beating_majority_baseline(tmp_path: Path) -> None:
    rows = []
    start = date(2026, 1, 1)
    for day in range(8):
        for index in range(10):
            rows.append(
                {
                    "observation_date": (start + timedelta(days=day)).isoformat(),
                    "symbol": f"S{index}",
                    "asset_type": "equity",
                    "market_regime": "range_or_transition",
                    "future_direction": "up",
                    "return_1d_pct": 1 if index % 2 else -1,
                    "return_5d_pct": 0,
                    "range_pct": 1,
                    "volume_vs_prior_20_avg": 1,
                    "pcr": None,
                    "call_oi": None,
                    "put_oi": None,
                    "call_volume": None,
                    "put_volume": None,
                }
            )
    dataset = tmp_path / "majority.jsonl"
    dataset.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")

    report = evaluate_eod_walk_forward(
        dataset_file=str(dataset),
        report_file=str(tmp_path / "report.json"),
        minimum_train_dates=4,
        test_window_dates=2,
        epochs=2,
    )

    assert report.majority_accuracy == 100
    assert report.promotion_gate_passed is False
