from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trading_ai.config import MarketDataConfig, MarketDataProviderName
from trading_ai.zerodha_health import ZerodhaHealthChecker


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run a safe Zerodha Kite market-data health check.")
    parser.add_argument("--symbols", default="NIFTY,BANKNIFTY")
    parser.add_argument("--instrument-file", default="data/zerodha_instruments.csv")
    parser.add_argument("--refresh-instruments", action="store_true")
    parser.add_argument("--api-key", default=None)
    parser.add_argument("--access-token", default=None)
    parser.add_argument("--base-url", default="https://api.kite.trade")
    parser.add_argument("--format", choices=["text", "json"], default="text")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    config = MarketDataConfig(
        provider=MarketDataProviderName.ZERODHA,
        instrument_file=args.instrument_file,
        api_key=args.api_key or os.getenv("KITE_API_KEY"),
        access_token=args.access_token or os.getenv("KITE_ACCESS_TOKEN"),
        base_url=args.base_url,
    )
    report = ZerodhaHealthChecker.from_symbol_text(
        config=config,
        symbols=args.symbols,
        refresh_instruments=args.refresh_instruments,
    ).run()

    if args.format == "json":
        print(report.to_json())
    else:
        print(report.to_text())

    if not report.ok:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
