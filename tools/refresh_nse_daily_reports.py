from __future__ import annotations

import argparse
from dataclasses import asdict
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trading_ai.nse_daily_reports import (
    refresh_latest_nse_daily_reports,
    refresh_nse_daily_report_history,
)


def main() -> None:
    parser = argparse.ArgumentParser(description="Refresh latest official NSE daily reports.")
    parser.add_argument("--raw-root", default="data/history/raw/indian/nse_daily")
    parser.add_argument(
        "--manifest-file",
        default="data/history/manifests/nse_daily_reports.json",
    )
    parser.add_argument("--holiday-file", default="data/nse_holidays.json")
    parser.add_argument("--sessions", type=int, default=1)
    args = parser.parse_args()
    report = (
        refresh_latest_nse_daily_reports(
            raw_root=args.raw_root,
            manifest_file=args.manifest_file,
            holiday_file=args.holiday_file,
        )
        if args.sessions == 1
        else refresh_nse_daily_report_history(
            sessions=args.sessions,
            raw_root=args.raw_root,
            manifest_file=args.manifest_file,
            holiday_file=args.holiday_file,
        )
    )
    print(json.dumps(asdict(report), sort_keys=True))


if __name__ == "__main__":
    main()
