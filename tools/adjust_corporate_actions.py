from __future__ import annotations

import argparse
from dataclasses import asdict
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trading_ai.corporate_action_adjustment import adjust_equity_candles


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Adjust NSE equity EOD candles.")
    parser.add_argument("--action-file", required=True)
    parser.add_argument(
        "--candle-file",
        default="data/history/normalized/nse_equity_eod_candles.jsonl",
    )
    parser.add_argument(
        "--output-file",
        default="data/history/normalized/nse_equity_eod_adjusted.jsonl",
    )
    args = parser.parse_args()
    print(json.dumps(asdict(adjust_equity_candles(**vars(args))), sort_keys=True))
