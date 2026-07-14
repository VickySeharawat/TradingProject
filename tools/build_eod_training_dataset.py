from __future__ import annotations

import argparse
from dataclasses import asdict
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trading_ai.eod_training_dataset import build_eod_training_dataset


def main() -> None:
    parser = argparse.ArgumentParser(description="Build leakage-safe NSE EOD training rows.")
    parser.add_argument(
        "--equity-candle-file",
        default="data/history/normalized/nse_equity_eod_candles.jsonl",
    )
    parser.add_argument(
        "--option-chain-file",
        default="data/history/normalized/nse_index_option_chains.jsonl",
    )
    parser.add_argument(
        "--output-file",
        default="data/history/datasets/nse_eod_training_rows.jsonl",
    )
    parser.add_argument(
        "--manifest-file",
        default="data/history/manifests/nse_eod_training_dataset.json",
    )
    parser.add_argument("--label-horizon-sessions", type=int, default=5)
    parser.add_argument("--cost-threshold-pct", type=float, default=0.10)
    args = parser.parse_args()
    report = build_eod_training_dataset(
        equity_candle_file=args.equity_candle_file,
        option_chain_file=args.option_chain_file,
        output_file=args.output_file,
        manifest_file=args.manifest_file,
        label_horizon_sessions=args.label_horizon_sessions,
        cost_threshold_pct=args.cost_threshold_pct,
    )
    print(json.dumps(asdict(report), sort_keys=True))


if __name__ == "__main__":
    main()
