from __future__ import annotations

import argparse
import time

from trading_ai.config import (
    AppConfig,
    JournalConfig,
    MarketDataConfig,
    MarketDataProviderName,
    PositionConfig,
)
from trading_ai.watchlist import PaperDecisionPipeline


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run an isolated Delta BTC/ETH paper decision.")
    parser.add_argument("--symbol", choices=["BTCUSD", "ETHUSD"], default="BTCUSD")
    parser.add_argument("--warmup-seconds", type=float, default=6.0)
    parser.add_argument("--journal-file", default="data/delta_trade_journal.jsonl")
    parser.add_argument("--positions-file", default="data/delta_paper_positions.json")
    parser.add_argument("--no-journal", action="store_true")
    parser.add_argument("--no-positions", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    pipeline = PaperDecisionPipeline(
        AppConfig(
            market_data=MarketDataConfig(provider=MarketDataProviderName.DELTA),
            journal=JournalConfig(enabled=not args.no_journal, file_path=args.journal_file),
            positions=PositionConfig(enabled=not args.no_positions, file_path=args.positions_file),
        ),
        strategy_mode="unified",
    )
    pipeline.run_symbol(args.symbol)
    time.sleep(args.warmup_seconds)
    print(pipeline.run_symbol(args.symbol).to_json())


if __name__ == "__main__":
    main()
