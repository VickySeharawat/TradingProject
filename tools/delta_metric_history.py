from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import json
import time

from trading_ai.crypto_metric_history import capture_crypto_metric_history


def main() -> None:
    parser = argparse.ArgumentParser(description="Capture Delta funding and OI history.")
    parser.add_argument("--symbols", default="BTCUSD,ETHUSD")
    parser.add_argument("--history-file", default="data/delta_crypto_metric_history.jsonl")
    parser.add_argument("--hours", type=int)
    parser.add_argument("--days", type=int)
    parser.add_argument("--start", help="Inclusive ISO-8601 timestamp or Unix seconds.")
    parser.add_argument("--end", help="Exclusive ISO-8601 timestamp or Unix seconds (default: now).")
    parser.add_argument("--resolution", default="1m")
    parser.add_argument("--metrics", default="funding,oi,mark")
    parser.add_argument("--watch-interval", type=float, default=0)
    args = parser.parse_args()
    while True:
        end = _timestamp(args.end) if args.end else int(datetime.now(timezone.utc).timestamp())
        if args.start:
            start = _timestamp(args.start)
        elif args.days is not None:
            start = end - int(timedelta(days=args.days).total_seconds())
        else:
            start = end - int(timedelta(hours=args.hours or 24).total_seconds())
        rows = capture_crypto_metric_history(
            symbols=tuple(item.strip() for item in args.symbols.split(",") if item.strip()),
            start=start,
            end=end,
            history_file=args.history_file,
            resolution=args.resolution,
            metrics=tuple(item.strip() for item in args.metrics.split(",") if item.strip()),
        )
        print(json.dumps({"rows": len(rows), "history_file": args.history_file}))
        if args.watch_interval <= 0:
            return
        time.sleep(args.watch_interval)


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
