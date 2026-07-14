from __future__ import annotations

import argparse
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trading_ai.crypto_historical_candles import download_crypto_historical_candles


def main() -> None:
    parser = argparse.ArgumentParser(description="Download Delta historical candles.")
    parser.add_argument("--symbols", default="BTCUSD,ETHUSD")
    parser.add_argument("--hours", type=int)
    parser.add_argument("--days", type=int)
    parser.add_argument("--start", help="Inclusive ISO-8601 timestamp or Unix seconds.")
    parser.add_argument("--end", help="Exclusive ISO-8601 timestamp or Unix seconds (default: now).")
    parser.add_argument("--resolution", default="1m")
    parser.add_argument("--chunk-hours", type=int, default=24)
    parser.add_argument("--candle-file", default="data/delta_historical_candles.jsonl")
    parser.add_argument("--raw-dir", default="data/history/raw/delta")
    parser.add_argument(
        "--manifest-file",
        default="data/history/manifests/delta_historical_candles.json",
    )
    args = parser.parse_args()
    if args.chunk_hours <= 0:
        parser.error("--chunk-hours must be greater than zero")
    supplied_windows = sum(value is not None for value in (args.hours, args.days, args.start))
    if supplied_windows > 1:
        parser.error("Use only one of --hours, --days or --start.")
    if args.hours is not None and args.hours <= 0:
        parser.error("--hours must be greater than zero")
    if args.days is not None and args.days <= 0:
        parser.error("--days must be greater than zero")

    end = _timestamp(args.end) if args.end else int(datetime.now(timezone.utc).timestamp())
    if args.start:
        start = _timestamp(args.start)
    elif args.days is not None:
        start = end - int(timedelta(days=args.days).total_seconds())
    else:
        start = end - int(timedelta(hours=args.hours or 24).total_seconds())
    report = download_crypto_historical_candles(
        symbols=tuple(item.strip() for item in args.symbols.split(",") if item.strip()),
        start=start,
        end=end,
        candle_file=args.candle_file,
        raw_dir=args.raw_dir,
        manifest_file=args.manifest_file,
        resolution=args.resolution,
        chunk_seconds=args.chunk_hours * 3_600,
    )
    print(json.dumps(asdict(report), sort_keys=True))


def _timestamp(value: str) -> int:
    try:
        return int(value)
    except ValueError:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return int(parsed.timestamp())


if __name__ == "__main__":
    main()
