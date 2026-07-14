from __future__ import annotations

import argparse
import json
from datetime import date
from decimal import Decimal
from pathlib import Path

from trading_ai.bse_udiff import export_bse_cash_candle_csv, iter_bse_udiff
from trading_ai.data_engine.historical_backfill import HistoricalCandleBackfillImporter


def _json_default(value: object) -> str:
    if isinstance(value, (date, Decimal)):
        return str(value)
    raise TypeError(f"Cannot serialize {type(value).__name__}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Parse an official BSE UDiFF bhav-copy CSV or ZIP."
    )
    parser.add_argument("input", type=Path)
    parser.add_argument(
        "--output",
        type=Path,
        help="Optional JSONL destination; otherwise print a summary.",
    )
    parser.add_argument(
        "--candle-file",
        type=Path,
        help="Also hydrate BSE cash rows into the generic candle store.",
    )
    args = parser.parse_args()

    if args.candle_file:
        temporary = args.candle_file.with_suffix(".bse_import.csv")
        try:
            exported = export_bse_cash_candle_csv(args.input, temporary)
            report = HistoricalCandleBackfillImporter().import_csv(
                source_file=str(temporary),
                candle_file=str(args.candle_file),
            )
        finally:
            temporary.unlink(missing_ok=True)
        print(
            f"Hydrated {report.imported} BSE cash candles "
            f"({report.duplicates} duplicates, {report.conflicts} conflicts, "
            f"{report.rejected} rejected; {exported} exported)"
        )
        return

    rows = iter_bse_udiff(args.input)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        count = 0
        with args.output.open("w", encoding="utf-8", newline="\n") as output:
            for row in rows:
                output.write(json.dumps(row, default=_json_default) + "\n")
                count += 1
        print(f"Imported {count} BSE UDiFF rows to {args.output}")
        return

    count = 0
    trading_dates: set[str] = set()
    segments: set[str] = set()
    for row in rows:
        count += 1
        trading_dates.add(str(row["TradDt"]))
        segments.add(str(row["Sgmt"]))
    print(
        f"Validated {count} BSE UDiFF rows; "
        f"dates={','.join(sorted(trading_dates))}; "
        f"segments={','.join(sorted(segments))}"
    )


if __name__ == "__main__":
    main()
