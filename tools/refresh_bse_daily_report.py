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

from trading_ai.bse_daily_reports import refresh_latest_bse_daily_report
from trading_ai.bse_udiff import export_bse_cash_candle_csv
from trading_ai.data_engine.historical_backfill import HistoricalCandleBackfillImporter


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Refresh the latest official BSE cash UDiFF report."
    )
    parser.add_argument("--raw-root", default="data/history/raw/indian/bse_daily")
    parser.add_argument(
        "--manifest-file",
        default="data/history/manifests/bse_daily_reports.json",
    )
    parser.add_argument("--holiday-file", default="data/nse_holidays.json")
    parser.add_argument(
        "--candle-file",
        default="data/history/normalized/bse_cash_candles.jsonl",
    )
    args = parser.parse_args()
    candle_file = args.candle_file
    refresh_args = {
        "raw_root": args.raw_root,
        "manifest_file": args.manifest_file,
        "holiday_file": args.holiday_file,
    }
    report = refresh_latest_bse_daily_report(**refresh_args)
    result = {"refresh": asdict(report)}
    if candle_file:
        with tempfile.TemporaryDirectory() as temporary:
            candle_csv = str(Path(temporary) / "bse_cash_candles.csv")
            exported = export_bse_cash_candle_csv(report.file, candle_csv)
            hydration = HistoricalCandleBackfillImporter().import_csv(
                source_file=candle_csv,
                candle_file=candle_file,
            )
        result["candle_exported"] = exported
        result["candle_hydration"] = asdict(hydration)
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
