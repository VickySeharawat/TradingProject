from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trading_ai.data_engine.historical_backfill import HistoricalCandleBackfillImporter  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Import source-neutral historical Indian OHLC candles from CSV."
    )
    parser.add_argument("--source-file", required=True)
    parser.add_argument("--candle-file", default="data/indian_ohlc_candles.jsonl")
    parser.add_argument("--json", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    report = HistoricalCandleBackfillImporter().import_csv(
        source_file=args.source_file,
        candle_file=args.candle_file,
    )
    payload = report.__dict__
    if args.json:
        print(json.dumps(payload, indent=2))
        return
    print("Indian Historical Candle Backfill")
    print("=================================")
    print(f"Source: {report.source_file}")
    print(f"Candle store: {report.candle_file}")
    print(f"Imported: {report.imported}")
    print(f"Duplicates: {report.duplicates}")
    print(f"Conflicts preserved: {report.conflicts}")
    print(f"Rejected: {report.rejected}")


if __name__ == "__main__":
    main()
