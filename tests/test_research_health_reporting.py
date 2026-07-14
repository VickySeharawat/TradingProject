from __future__ import annotations

import json

from trading_ai.reporting import _research_health


def test_research_health_reports_gate_and_fold_drift(tmp_path):
    model = tmp_path / "model.json"
    model.write_text(
        json.dumps(
            {
                "status": "research_only",
                "promotion_gate_passed": False,
                "accuracy": {"validation": 44, "test": 42},
                "baseline_floor": {"validation": 45, "test": 50},
            }
        ),
        encoding="utf-8",
    )
    walk = tmp_path / "walk.json"
    walk.write_text(
        json.dumps(
            {
                "promotion_gate_passed": False,
                "overall": {"model": 50, "momentum": 48},
                "by_regime": {"bearish": {"model": 40, "momentum": 53}},
                "folds": [
                    {"accuracy": {"model": 40}},
                    {"accuracy": {"model": 50}},
                ],
            }
        ),
        encoding="utf-8",
    )

    scenario = tmp_path / "scenario.json"
    scenario.write_text(
        json.dumps(
            {
                "summary": {"directional_accuracy": 50, "coverage_pct": 7},
                "data_fidelity": {"level": "eod_prior_close_proxy"},
            }
        ),
        encoding="utf-8",
    )

    health = _research_health(str(model), str(walk), str(scenario))

    assert health["status"] == "research_only"
    assert health["promotion_gate_passed"] is False
    assert health["decision_influence"] is False
    assert health["drift"]["status"] == "improving"
    assert health["walk_forward"]["by_regime"]["bearish"]["model"] == 40
    assert health["scenario_replay"]["directional_accuracy"] == 50
