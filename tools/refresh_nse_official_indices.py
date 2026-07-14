from __future__ import annotations

import argparse
from dataclasses import asdict
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trading_ai.nse_official_index_refresh import refresh_latest_nse_official_indices


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Refresh official NIFTY, BANKNIFTY, and India VIX history."
    )
    parser.add_argument(
        "--raw-root", default="data/history/raw/indian/nse_official_indices"
    )
    parser.add_argument(
        "--manifest-file",
        default="data/history/manifests/nse_official_indices.json",
    )
    parser.add_argument(
        "--normalized-file",
        default="data/history/normalized/nse_official_indices.jsonl",
    )
    parser.add_argument("--candle-file", default="data/indian_ohlc_candles.jsonl")
    parser.add_argument("--holiday-file", default="data/nse_holidays.json")
    args = parser.parse_args()
    print(
        json.dumps(
            asdict(refresh_latest_nse_official_indices(**vars(args))),
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
