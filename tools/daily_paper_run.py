from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trading_ai.config import (
    AppConfig,
    ExecutionBrokerName,
    ExecutionConfig,
    JournalConfig,
    MarketDataConfig,
    MarketDataProviderName,
    PositionConfig,
)
from trading_ai.daily_run import DailyPaperRunner, DailyRunConfig
from trading_ai.data_engine.instruments import ZerodhaInstrumentStore
from trading_ai.execution_engine.daily_artifacts import write_daily_run_artifact
from trading_ai.reporting import build_react_dashboard_data, write_react_dashboard_data
from trading_ai.watchlist import parse_watchlist


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the full daily paper workflow.")
    parser.add_argument("--watchlist", default="NIFTY,BANKNIFTY,FINNIFTY")
    parser.add_argument(
        "--provider",
        default=MarketDataProviderName.MOCK.value,
        choices=[provider.value for provider in MarketDataProviderName],
    )
    parser.add_argument("--replay-file", default=None)
    parser.add_argument("--instrument-file", default="data/zerodha_instruments.csv")
    parser.add_argument("--refresh-instruments", action="store_true")
    parser.add_argument("--api-key", default=None)
    parser.add_argument("--access-token", default=None)
    parser.add_argument("--base-url", default="https://api.kite.trade")
    parser.add_argument("--kotak-session-service-url", default="http://127.0.0.1:8765")
    parser.add_argument("--indian-feature-history-file", default=None)
    parser.add_argument("--indian-candle-feature-history-file", default=None)
    parser.add_argument("--indian-advisory-history-file", default=None)
    parser.add_argument(
        "--execution-broker",
        default=ExecutionBrokerName.PAPER.value,
        choices=[broker.value for broker in ExecutionBrokerName],
    )
    parser.add_argument(
        "--intended-orders-file",
        default="data/shoonya_intended_orders.jsonl",
    )
    parser.add_argument("--enable-live-order-placement", action="store_true")
    parser.add_argument("--journal-file", default="data/trade_journal.jsonl")
    parser.add_argument("--positions-file", default="data/paper_positions.json")
    parser.add_argument("--no-journal", action="store_true")
    parser.add_argument("--no-positions", action="store_true")
    parser.add_argument("--stop-loss", type=float, default=1000.0)
    parser.add_argument("--target", type=float, default=2000.0)
    parser.add_argument("--apply-exits", action="store_true")
    parser.add_argument("--no-session-risk-gate", action="store_true")
    parser.add_argument("--max-open-positions", type=int, default=None)
    parser.add_argument("--max-positions-per-symbol", type=int, default=None)
    parser.add_argument("--max-open-risk", type=float, default=None)
    parser.add_argument("--format", choices=["text", "json"], default="text")
    parser.add_argument(
        "--write-report",
        action="store_true",
        help="Save the printed daily report under the report directory.",
    )
    parser.add_argument("--report-dir", default="reports")
    parser.add_argument("--agent-performance-file", default=None)
    parser.add_argument(
        "--refresh-react-dashboard",
        action="store_true",
        help="Refresh the React dashboard data feed after the daily run.",
    )
    parser.add_argument(
        "--react-dashboard-data",
        default="nse-dashboard/public/dashboard-data.json",
        help="Output path for the React dashboard JSON data feed.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    provider = MarketDataProviderName(args.provider)
    api_key = args.api_key
    access_token = args.access_token
    if provider == MarketDataProviderName.ZERODHA:
        api_key = api_key or os.getenv("KITE_API_KEY")
        access_token = access_token or os.getenv("KITE_ACCESS_TOKEN")

    if args.refresh_instruments:
        output = ZerodhaInstrumentStore(
            file_path=args.instrument_file,
            api_key=api_key,
            access_token=access_token,
            base_url=args.base_url,
        ).download()
        print(f"Refreshed Zerodha instruments: {output}")

    app_config = AppConfig(
        market_data=MarketDataConfig(
            provider=provider,
            replay_file=args.replay_file,
            instrument_file=args.instrument_file,
            api_key=api_key,
            access_token=access_token,
            base_url=args.base_url,
            kotak_session_service_url=args.kotak_session_service_url,
            indian_feature_history_file=args.indian_feature_history_file,
            indian_candle_feature_history_file=args.indian_candle_feature_history_file,
            indian_advisory_history_file=args.indian_advisory_history_file,
        ),
        execution=ExecutionConfig(
            broker=ExecutionBrokerName(args.execution_broker),
            live_order_placement_enabled=args.enable_live_order_placement,
            intended_orders_file=args.intended_orders_file,
        ),
        journal=JournalConfig(
            enabled=not args.no_journal,
            file_path=args.journal_file,
        ),
        positions=PositionConfig(
            enabled=not args.no_positions,
            file_path=args.positions_file,
        ),
    )
    report = DailyPaperRunner(
        app_config=app_config,
        run_config=DailyRunConfig(
            stop_loss=args.stop_loss,
            target=args.target,
            apply_exits=args.apply_exits,
            enforce_session_risk=not args.no_session_risk_gate,
            max_open_positions=args.max_open_positions,
            max_positions_per_symbol=args.max_positions_per_symbol,
            max_open_risk=args.max_open_risk,
        ),
    ).run(parse_watchlist(args.watchlist))

    if args.format == "json":
        print(report.to_json())
    else:
        print(report.to_text())

    if args.write_report:
        report_path = write_daily_run_artifact(
            report=report,
            output_dir=args.report_dir,
            output_format=args.format,
        )
        print(f"Saved report: {report_path}")

    if args.refresh_react_dashboard:
        dashboard_data = build_react_dashboard_data(
            journal_file=args.journal_file,
            positions_file=args.positions_file,
            reports_dir=args.report_dir,
            stop_loss=args.stop_loss,
            target=args.target,
            session_risk_gate=not args.no_session_risk_gate,
            max_open_positions=args.max_open_positions,
            max_positions_per_symbol=args.max_positions_per_symbol,
            max_open_risk=args.max_open_risk,
            provider=MarketDataProviderName(args.provider),
            replay_file=args.replay_file,
            instrument_file=args.instrument_file,
            api_key=api_key,
            access_token=access_token,
            base_url=args.base_url,
            agent_performance_file=args.agent_performance_file,
        )
        dashboard_path = write_react_dashboard_data(
            dashboard_data,
            args.react_dashboard_data,
        )
        print(f"Refreshed React dashboard data: {dashboard_path}")


if __name__ == "__main__":
    main()
