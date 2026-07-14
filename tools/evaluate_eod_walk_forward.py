from __future__ import annotations

import argparse
from dataclasses import asdict
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trading_ai.eod_walk_forward import evaluate_eod_walk_forward


def main() -> None:
    parser = argparse.ArgumentParser(description="Run NSE EOD walk-forward evaluation.")
    parser.add_argument(
        "--dataset-file",
        default="data/history/datasets/nse_eod_training_rows.jsonl",
    )
    parser.add_argument(
        "--report-file",
        default="data/history/reports/nse_eod_walk_forward.json",
    )
    parser.add_argument("--minimum-train-dates", type=int, default=60)
    parser.add_argument("--test-window-dates", type=int, default=20)
    parser.add_argument("--epochs", type=int, default=5)
    parser.add_argument("--max-train-rows", type=int, default=100000)
    args = parser.parse_args()
    report = evaluate_eod_walk_forward(
        dataset_file=args.dataset_file,
        report_file=args.report_file,
        minimum_train_dates=args.minimum_train_dates,
        test_window_dates=args.test_window_dates,
        epochs=args.epochs,
        max_train_rows=args.max_train_rows,
    )
    print(json.dumps(asdict(report), sort_keys=True))


if __name__ == "__main__":
    main()
