from __future__ import annotations

import argparse
from dataclasses import asdict
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trading_ai.eod_baseline_evaluation import evaluate_eod_baselines


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate NSE EOD training baselines.")
    parser.add_argument(
        "--dataset-file",
        default="data/history/datasets/nse_eod_training_rows.jsonl",
    )
    parser.add_argument(
        "--report-file",
        default="data/history/reports/nse_eod_baselines.json",
    )
    args = parser.parse_args()
    print(
        json.dumps(
            asdict(
                evaluate_eod_baselines(
                    dataset_file=args.dataset_file,
                    report_file=args.report_file,
                )
            ),
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
