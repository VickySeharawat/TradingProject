from __future__ import annotations

import argparse
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trading_ai.config import AppConfig, JournalConfig, MarketDataConfig, MarketDataProviderName, PositionConfig
from trading_ai.delta_paper_runner import DeltaContinuousConfig, DeltaContinuousPaperRunner
from trading_ai.watchlist import parse_watchlist


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Continuously run isolated Delta BTC/ETH paper trading.")
    parser.add_argument("--watchlist", default="BTCUSD,ETHUSD")
    parser.add_argument("--interval-seconds", type=float, default=5.0)
    parser.add_argument("--iterations", type=int, default=0, help="0 runs until stopped.")
    parser.add_argument("--stop-loss", type=float, default=1000.0)
    parser.add_argument("--target", type=float, default=2000.0)
    parser.add_argument("--apply-exits", action="store_true")
    parser.add_argument("--no-session-risk-gate", action="store_true")
    parser.add_argument("--max-open-positions", type=int, default=2)
    parser.add_argument("--max-positions-per-symbol", type=int, default=1)
    parser.add_argument("--max-open-risk", type=float, default=2000.0)
    parser.add_argument("--journal-file", default="data/delta_trade_journal.jsonl")
    parser.add_argument("--positions-file", default="data/delta_paper_positions.json")
    parser.add_argument("--forward-paper-file", default="data/strategy_builder/forward_paper.json")
    parser.add_argument("--no-journal", action="store_true")
    parser.add_argument("--no-positions", action="store_true")
    parser.add_argument("--format", choices=["text", "json"], default="text")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    runner = DeltaContinuousPaperRunner(
        AppConfig(
            market_data=MarketDataConfig(provider=MarketDataProviderName.DELTA),
            journal=JournalConfig(enabled=not args.no_journal, file_path=args.journal_file),
            positions=PositionConfig(enabled=not args.no_positions, file_path=args.positions_file),
        ),
        DeltaContinuousConfig(
            symbols=tuple(parse_watchlist(args.watchlist)),
            interval_seconds=args.interval_seconds,
            iterations=args.iterations,
            stop_loss=args.stop_loss,
            target=args.target,
            apply_exits=args.apply_exits,
            enforce_session_risk=not args.no_session_risk_gate,
            max_open_positions=args.max_open_positions,
            max_positions_per_symbol=args.max_positions_per_symbol,
            max_open_risk=args.max_open_risk,
            strategy_mode="unified",
            forward_paper_file=args.forward_paper_file,
        ),
    )
    runner.run(
        on_report=lambda report: print(
            report.to_json() if args.format == "json" else report.to_text(),
            flush=True,
        )
    )


if __name__ == "__main__":
    main()
