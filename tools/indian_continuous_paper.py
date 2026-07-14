from __future__ import annotations

import argparse
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trading_ai.config import AppConfig, JournalConfig, MarketDataConfig, MarketDataProviderName, PositionConfig
from trading_ai.indian_paper_runner import IndianContinuousConfig, IndianContinuousPaperRunner
from trading_ai.reporting import build_react_dashboard_data, write_react_dashboard_data
from trading_ai.watchlist import parse_watchlist


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Continuously run Kotak-backed Indian paper trading.")
    parser.add_argument("--watchlist", default="NIFTY,BANKNIFTY,FINNIFTY")
    parser.add_argument("--interval-seconds", type=float, default=60.0)
    parser.add_argument("--iterations", type=int, default=0, help="0 runs until stopped.")
    parser.add_argument("--kotak-session-service-url", default="http://127.0.0.1:8765")
    parser.add_argument("--indian-replay-store-file", default="data/nse_live_ticks.jsonl")
    parser.add_argument("--indian-candle-store-file", default="data/nse_live_candles.jsonl")
    parser.add_argument("--indian-depth-store-file", default="data/nse_depth_history.jsonl")
    parser.add_argument("--indian-breadth-history-file", default="data/nse_breadth_history.jsonl")
    parser.add_argument("--indian-feature-history-file", default="data/nse_live_ticks.jsonl")
    parser.add_argument(
        "--indian-candle-feature-history-file",
        default="data/indian_ohlc_candles.jsonl",
    )
    parser.add_argument("--indian-advisory-history-file", default=None)
    parser.add_argument("--stop-loss", type=float, default=1000.0)
    parser.add_argument("--target", type=float, default=2000.0)
    parser.add_argument("--apply-exits", action="store_true")
    parser.add_argument("--no-session-risk-gate", action="store_true")
    parser.add_argument("--max-open-positions", type=int, default=3)
    parser.add_argument("--max-positions-per-symbol", type=int, default=1)
    parser.add_argument("--max-open-risk", type=float, default=3000.0)
    parser.add_argument("--journal-file", default="data/nse_trade_journal.jsonl")
    parser.add_argument("--positions-file", default="data/nse_paper_positions.json")
    parser.add_argument("--no-journal", action="store_true")
    parser.add_argument("--no-positions", action="store_true")
    parser.add_argument("--refresh-react-dashboard", action="store_true")
    parser.add_argument("--react-dashboard-data", default="nse-dashboard/public/indian-dashboard-data.json")
    parser.add_argument("--agent-performance-file", default=None)
    parser.add_argument("--format", choices=["text", "json"], default="text")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    runner = IndianContinuousPaperRunner(
        AppConfig(
            market_data=MarketDataConfig(
                provider=MarketDataProviderName.KOTAK,
                kotak_session_service_url=args.kotak_session_service_url,
                indian_replay_store_file=args.indian_replay_store_file,
                indian_candle_store_file=args.indian_candle_store_file,
                indian_depth_store_file=args.indian_depth_store_file,
                indian_breadth_history_file=args.indian_breadth_history_file,
                indian_feature_history_file=args.indian_feature_history_file,
                indian_candle_feature_history_file=args.indian_candle_feature_history_file,
                indian_advisory_history_file=args.indian_advisory_history_file,
            ),
            journal=JournalConfig(enabled=not args.no_journal, file_path=args.journal_file),
            positions=PositionConfig(enabled=not args.no_positions, file_path=args.positions_file),
        ),
        IndianContinuousConfig(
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
        ),
    )
    def report_iteration(report) -> None:
        print(report.to_json() if args.format == "json" else report.to_text(), flush=True)
        if args.refresh_react_dashboard:
            dashboard_data = build_react_dashboard_data(
                journal_file=args.journal_file,
                positions_file=args.positions_file,
                stop_loss=args.stop_loss,
                target=args.target,
                session_risk_gate=not args.no_session_risk_gate,
                max_open_positions=args.max_open_positions,
                max_positions_per_symbol=args.max_positions_per_symbol,
                max_open_risk=args.max_open_risk,
                provider=MarketDataProviderName.KOTAK,
                agent_performance_file=args.agent_performance_file,
                brain_outputs=runner.pipeline._last_brain_outputs,
                brain_config=runner.pipeline.unified_brain.get_config(),
                brain_weights=runner.pipeline.unified_brain.get_weights(),
                backtest={
                    "label": "Live unified paper decision",
                    "contributions": runner.pipeline._last_brain_collaboration.get(
                        "contributions", {}
                    ),
                },
                strategy_profile_scores=runner.pipeline._last_strategy_profile_score_by_symbol,
            )
            dashboard_data["collaboration"] = runner.pipeline._last_brain_collaboration
            write_react_dashboard_data(dashboard_data, args.react_dashboard_data)

    runner.run(on_report=report_iteration)


if __name__ == "__main__":
    main()
