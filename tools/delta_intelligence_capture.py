from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import time


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trading_ai.crypto_intelligence_capture import (  # noqa: E402
    JsonlCryptoIntelligenceStore,
    capture_crypto_intelligence,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Capture isolated Delta BTC/ETH intelligence observations without trading."
    )
    parser.add_argument("--service-url", default="http://127.0.0.1:8766")
    parser.add_argument("--observation-file", default="data/delta_intelligence_observations.jsonl")
    parser.add_argument("--interval-seconds", type=float, default=5.0)
    parser.add_argument("--iterations", type=int, default=1, help="0 runs until stopped.")
    parser.add_argument("--json", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    store = JsonlCryptoIntelligenceStore(args.observation_file)
    iteration = 1
    while args.iterations <= 0 or iteration <= args.iterations:
        try:
            report = capture_crypto_intelligence(service_url=args.service_url, store=store)
        except Exception as exc:
            if args.iterations > 0:
                raise
            print(f"Delta intelligence capture failed: {exc}", file=sys.stderr, flush=True)
            time.sleep(args.interval_seconds)
            continue
        report["iteration"] = iteration
        print(json.dumps(report, indent=2) if args.json else _format_report(report), flush=True)
        iteration += 1
        if args.iterations <= 0 or iteration <= args.iterations:
            time.sleep(args.interval_seconds)


def _format_report(report: dict) -> str:
    return (
        f"Delta intelligence capture {report['iteration']}: "
        f"received={report['received']}, appended={report['appended']}, "
        f"file={report['observation_file']}"
    )


if __name__ == "__main__":
    main()
