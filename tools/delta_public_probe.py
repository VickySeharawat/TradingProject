from __future__ import annotations

import argparse
from dataclasses import asdict
from datetime import datetime
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trading_ai.config import MarketDataConfig, MarketDataProviderName
from trading_ai.data_engine.providers import build_market_data_provider


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Fetch Delta Exchange BTC/ETH public paper data.")
    parser.add_argument("--symbols", default="BTCUSD,ETHUSD")
    parser.add_argument("--base-url", default="https://api.india.delta.exchange")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    provider = build_market_data_provider(
        MarketDataConfig(
            provider=MarketDataProviderName.DELTA,
            base_url=args.base_url,
        )
    )
    snapshots = [
        asdict(provider.get_latest_context(symbol.strip()).snapshot)
        for symbol in args.symbols.split(",")
        if symbol.strip()
    ]
    print(json.dumps(snapshots, default=_json_default, indent=2))


def _json_default(value):
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


if __name__ == "__main__":
    main()
