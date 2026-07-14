from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime
import json
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description="Audit normalized crypto metric JSONL history.")
    parser.add_argument("history_file")
    parser.add_argument("--expected-seconds", type=int, default=300)
    args = parser.parse_args()

    series: dict[tuple[str, str], list[datetime]] = defaultdict(list)
    with Path(args.history_file).open(encoding="utf-8") as source:
        for line in source:
            row = json.loads(line)
            series[(str(row["symbol"]), str(row["metric"]))].append(
                datetime.fromisoformat(str(row["captured_at"]))
            )

    reports = []
    for (symbol, metric), timestamps in sorted(series.items()):
        timestamps.sort()
        duplicate_steps = sum(current == previous for previous, current in zip(timestamps, timestamps[1:]))
        gap_steps = sum(
            (current - previous).total_seconds() != args.expected_seconds
            for previous, current in zip(timestamps, timestamps[1:])
        )
        reports.append({
            "symbol": symbol,
            "metric": metric,
            "rows": len(timestamps),
            "first": timestamps[0].isoformat(),
            "last": timestamps[-1].isoformat(),
            "duplicate_steps": duplicate_steps,
            "non_contiguous_steps": gap_steps,
        })
    print(json.dumps({
        "file": args.history_file,
        "rows": sum(row["rows"] for row in reports),
        "series": reports,
        "passed": bool(reports) and all(row["duplicate_steps"] == 0 for row in reports),
    }, sort_keys=True))


if __name__ == "__main__":
    main()
