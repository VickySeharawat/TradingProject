from __future__ import annotations

import argparse
from datetime import datetime
import json
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description="Audit a normalized JSONL candle file.")
    parser.add_argument("candle_file")
    parser.add_argument("--expected-seconds", type=int, default=60)
    args = parser.parse_args()

    rows = duplicates = non_contiguous = bad_ohlc = 0
    first: datetime | None = None
    last: datetime | None = None
    previous: datetime | None = None
    symbols: set[str] = set()
    with Path(args.candle_file).open(encoding="utf-8") as source:
        for line in source:
            payload = json.loads(line)
            timestamp = datetime.fromisoformat(str(payload["interval_start"]))
            rows += 1
            first = first or timestamp
            last = timestamp
            symbols.add(str(payload["symbol"]))
            if previous is not None:
                seconds = (timestamp - previous).total_seconds()
                duplicates += int(seconds == 0)
                non_contiguous += int(seconds != args.expected_seconds)
            previous = timestamp
            open_price = float(payload["open"])
            high = float(payload["high"])
            low = float(payload["low"])
            close = float(payload["close"])
            bad_ohlc += int(high < max(open_price, close, low) or low > min(open_price, close, high))

    report = {
        "file": args.candle_file,
        "rows": rows,
        "symbols": sorted(symbols),
        "first": first.isoformat() if first else None,
        "last": last.isoformat() if last else None,
        "expected_seconds": args.expected_seconds,
        "duplicate_steps": duplicates,
        "non_contiguous_steps": non_contiguous,
        "bad_ohlc_rows": bad_ohlc,
        "passed": rows > 0 and duplicates == 0 and non_contiguous == 0 and bad_ohlc == 0,
    }
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
