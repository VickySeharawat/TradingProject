from __future__ import annotations

import argparse
from dataclasses import asdict
import json
import time

from trading_ai.crypto_candle_capture import capture_crypto_candles


def main() -> None:
    parser = argparse.ArgumentParser(description="Build durable Delta mark-price candles.")
    parser.add_argument(
        "--observation-file",
        default="data/delta_intelligence_observations.jsonl",
    )
    parser.add_argument(
        "--candle-file",
        default="data/delta_crypto_mark_candles.jsonl",
    )
    parser.add_argument("--interval-seconds", type=int, default=60)
    parser.add_argument("--watch-interval", type=float, default=0)
    args = parser.parse_args()
    while True:
        report = capture_crypto_candles(
            observation_file=args.observation_file,
            candle_file=args.candle_file,
            interval_seconds=args.interval_seconds,
        )
        print(json.dumps(asdict(report), sort_keys=True))
        if args.watch_interval <= 0:
            return
        time.sleep(args.watch_interval)


if __name__ == "__main__":
    main()
