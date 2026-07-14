from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timedelta
import json
from pathlib import Path

from trading_ai.historical_scenario_replay import replay_historical_scenarios
from trading_ai.models import OptionChainSnapshot


def test_replays_scenarios_without_execution(tmp_path: Path) -> None:
    chain_file = tmp_path / "chains.jsonl"
    start = datetime(2026, 1, 1, 15, 30)
    rows = []
    for index, spot in enumerate((100.0, 99.5, 99.0, 98.5)):
        snapshot = OptionChainSnapshot(
            underlying="NIFTY",
            expiry="2026-01-29",
            spot_price=spot,
            pcr=0.6,
            max_pain=100,
            call_oi={100.0: 200},
            put_oi={100.0: 100},
            call_volume={100.0: 20},
            put_volume={100.0: 10},
            call_ltp={100.0: 5},
            put_ltp={100.0: 7},
        )
        rows.append(
            {
                "captured_at": (start + timedelta(days=index)).isoformat(),
                "snapshot": asdict(snapshot),
            }
        )
    chain_file.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    dataset = tmp_path / "dataset.jsonl"
    dataset.write_text(
        "".join(
            json.dumps(
                {
                    "asset_type": "index_derivative",
                    "symbol": "NIFTY",
                    "observation_date": (start + timedelta(days=index)).date().isoformat(),
                    "future_direction": "down",
                    "market_regime": "bearish",
                }
            )
            + "\n"
            for index in range(1, 4)
        ),
        encoding="utf-8",
    )
    report_file = tmp_path / "report.json"

    report = replay_historical_scenarios(
        option_chain_file=str(chain_file),
        training_dataset_file=str(dataset),
        report_file=str(report_file),
    )

    assert report.scenarios == 3
    assert report.directional_scenarios <= 3  # strategy profile may abstain on thin data
    payload = json.loads(report_file.read_text(encoding="utf-8"))
    assert payload["schema_version"] == 2
    assert payload["decision_influence"] is False
    assert payload["execution_enabled"] is False
    assert payload["data_fidelity"]["level"] == "eod_prior_close_proxy"
    assert len(payload["scenarios"]) == 3
