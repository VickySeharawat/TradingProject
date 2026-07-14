from __future__ import annotations

import argparse
from dataclasses import asdict
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trading_ai.historical_scenario_replay import replay_historical_scenarios


def main() -> None:
    parser = argparse.ArgumentParser(description="Replay first-brain NSE EOD scenarios.")
    parser.add_argument(
        "--option-chain-file",
        default="data/history/normalized/nse_index_option_chains.jsonl",
    )
    parser.add_argument(
        "--training-dataset-file",
        default="data/history/datasets/nse_eod_training_rows.jsonl",
    )
    parser.add_argument(
        "--report-file",
        default="data/history/reports/nse_historical_scenario_replay.json",
    )
    args = parser.parse_args()
    print(
        json.dumps(
            asdict(
                replay_historical_scenarios(
                    option_chain_file=args.option_chain_file,
                    training_dataset_file=args.training_dataset_file,
                    report_file=args.report_file,
                )
            ),
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
