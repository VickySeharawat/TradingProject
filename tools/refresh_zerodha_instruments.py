from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trading_ai.data_engine.instruments import ZerodhaInstrumentStore


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Download and cache the Zerodha Kite instrument master CSV."
    )
    parser.add_argument("--api-key", default=None)
    parser.add_argument("--access-token", default=None)
    parser.add_argument("--base-url", default="https://api.kite.trade")
    parser.add_argument("--output", default="data/zerodha_instruments.csv")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    store = ZerodhaInstrumentStore(
        file_path=args.output,
        api_key=args.api_key or os.getenv("KITE_API_KEY"),
        access_token=args.access_token or os.getenv("KITE_ACCESS_TOKEN"),
        base_url=args.base_url,
    )
    output_path = store.download()
    resolver = store.load()
    print(f"Saved {len(resolver.instruments)} instruments to {output_path}")


if __name__ == "__main__":
    main()
