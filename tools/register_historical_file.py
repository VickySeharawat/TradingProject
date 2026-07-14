from __future__ import annotations

import argparse
from dataclasses import asdict
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trading_ai.manual_history_intake import register_manual_history_file


def main() -> None:
    parser = argparse.ArgumentParser(description="Register a manual exchange history file.")
    parser.add_argument("--source-file", required=True)
    parser.add_argument("--exchange", choices=("nse", "bse"), required=True)
    parser.add_argument(
        "--dataset",
        choices=("index", "equity_eod", "fo_contract", "bhavcopy"),
        required=True,
    )
    parser.add_argument("--source-url", required=True)
    parser.add_argument("--market-from", required=True)
    parser.add_argument("--market-to", required=True)
    parser.add_argument("--raw-root", default="data/history/raw/indian")
    parser.add_argument(
        "--manifest-file",
        default="data/history/manifests/indian_manual_sources.json",
    )
    args = parser.parse_args()
    report = register_manual_history_file(
        source_file=args.source_file,
        raw_root=args.raw_root,
        manifest_file=args.manifest_file,
        exchange=args.exchange,
        dataset=args.dataset,
        source_url=args.source_url,
        market_from=args.market_from,
        market_to=args.market_to,
    )
    print(json.dumps(asdict(report), sort_keys=True))


if __name__ == "__main__":
    main()
