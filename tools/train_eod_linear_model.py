from __future__ import annotations

import argparse
from dataclasses import asdict
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trading_ai.eod_linear_model import train_eod_linear_model


def main() -> None:
    parser = argparse.ArgumentParser(description="Train advisory-only NSE EOD linear model.")
    parser.add_argument(
        "--dataset-file",
        default="data/history/datasets/nse_eod_training_rows.jsonl",
    )
    parser.add_argument(
        "--baseline-report-file",
        default="data/history/reports/nse_eod_baselines.json",
    )
    parser.add_argument(
        "--model-file",
        default="data/history/models/nse_eod_linear_model.json",
    )
    parser.add_argument("--epochs", type=int, default=40)
    parser.add_argument("--learning-rate", type=float, default=0.05)
    args = parser.parse_args()
    report = train_eod_linear_model(
        dataset_file=args.dataset_file,
        baseline_report_file=args.baseline_report_file,
        model_file=args.model_file,
        epochs=args.epochs,
        learning_rate=args.learning_rate,
    )
    print(json.dumps(asdict(report), sort_keys=True))


if __name__ == "__main__":
    main()
