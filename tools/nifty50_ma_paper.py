from __future__ import annotations

import argparse
from pathlib import Path
import sys
import time


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trading_ai.config import (  # noqa: E402
    AppConfig,
    JournalConfig,
    MarketDataConfig,
    MarketDataProviderName,
    PositionConfig,
)
from trading_ai.indian_paper_runner import (  # noqa: E402
    IndianContinuousConfig,
    IndianContinuousPaperRunner,
)
from trading_ai.nifty_equity_universe import (  # noqa: E402
    build_nifty50_under_price_universe,
    universe_file_exists,
)
from trading_ai.nse_constituent_refresh import refresh_constituent_universe  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run paper-only MA trend pullback strategy on NIFTY 50 shares below a price ceiling."
    )
    parser.add_argument("--constituent-file", default="data/nifty50_constituents.json")
    parser.add_argument("--refresh-universe", action="store_true")
    parser.add_argument("--max-price", type=float, default=1000.0)
    parser.add_argument("--interval-seconds", type=float, default=60.0)
    parser.add_argument("--iterations", type=int, default=0)
    parser.add_argument("--stop-loss", type=float, default=1000.0)
    parser.add_argument("--target", type=float, default=2000.0)
    parser.add_argument("--max-entry-notional", type=float, default=10000.0)
    parser.add_argument("--journal-file", default="data/nifty50_ma_trade_journal.jsonl")
    parser.add_argument("--positions-file", default="data/nifty50_ma_positions.json")
    parser.add_argument("--kotak-session-service-url", default="http://127.0.0.1:8765")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.refresh_universe or not universe_file_exists(args.constituent_file):
        refresh_constituent_universe(
            index_symbol="NIFTY",
            output_file=args.constituent_file,
        )
    instrument_map = {}
    while not instrument_map:
        try:
            instrument_map = build_nifty50_under_price_universe(
                args.constituent_file,
                max_price=args.max_price,
            )
        except Exception as exc:
            if args.iterations > 0:
                raise
            print(f"NIFTY 50 paper worker waiting for Kotak readiness: {exc}", flush=True)
        if instrument_map:
            break
        if args.iterations > 0:
            raise SystemExit(
                "No warmed NIFTY 50 cash quotes were below the configured price ceiling."
            )
        time.sleep(30)
    runner = IndianContinuousPaperRunner(
        AppConfig(
            market_data=MarketDataConfig(
                provider=MarketDataProviderName.KOTAK,
                kotak_session_service_url=args.kotak_session_service_url,
                instrument_map=instrument_map,
                indian_replay_store_file="data/nifty50_ma_ticks.jsonl",
                indian_candle_store_file="data/nifty50_ma_candles.jsonl",
                indian_feature_history_file="data/nifty50_ma_ticks.jsonl",
            ),
            journal=JournalConfig(enabled=True, file_path=args.journal_file),
            positions=PositionConfig(enabled=True, file_path=args.positions_file),
        ),
        IndianContinuousConfig(
            symbols=tuple(instrument_map),
            interval_seconds=args.interval_seconds,
            iterations=args.iterations,
            stop_loss=args.stop_loss,
            target=args.target,
            apply_exits=True,
            max_open_positions=len(instrument_map),
            max_positions_per_symbol=1,
            max_open_risk=len(instrument_map) * args.stop_loss,
            strategy_mode="ma_trend_pullback",
            equity_entry_notional=args.max_entry_notional,
        ),
    )
    runner.run(on_report=lambda report: print(report.to_text(), flush=True))


if __name__ == "__main__":
    main()
