from __future__ import annotations

import argparse
from dataclasses import asdict
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trading_ai.official_index_history import import_official_index_csv
from trading_ai.official_index_history import export_official_index_candle_csv
from trading_ai.data_engine.historical_backfill import HistoricalCandleBackfillImporter


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Import official NSE index/VIX CSV.")
    parser.add_argument("--source-file", required=True)
    parser.add_argument("--symbol", required=True)
    parser.add_argument(
        "--output-file",
        default="data/history/normalized/nse_official_indices.jsonl",
    )
    parser.add_argument(
        "--candle-file",
        help="Also hydrate the generic candle store used by FeatureEngine.",
    )
    args = parser.parse_args()
    candle_file = args.candle_file
    import_args = {
        "source_file": args.source_file,
        "symbol": args.symbol,
        "output_file": args.output_file,
    }
    result = {"index_import": asdict(import_official_index_csv(**import_args))}
    if candle_file:
        with tempfile.TemporaryDirectory() as temporary:
            candle_csv = str(Path(temporary) / "official_index_candles.csv")
            export = export_official_index_candle_csv(
                source_file=args.source_file,
                symbol=args.symbol,
                output_file=candle_csv,
            )
            hydration = HistoricalCandleBackfillImporter().import_csv(
                source_file=candle_csv,
                candle_file=candle_file,
            )
        result["candle_export"] = asdict(export)
        result["candle_hydration"] = asdict(hydration)
    print(json.dumps(result, sort_keys=True))
