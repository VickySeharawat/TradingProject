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
    JournalConfig,
    MarketDataConfig,
    MarketDataProviderName,
    PositionConfig,
)
from trading_ai.daily_run import DailyPaperRunner, DailyRunConfig
from trading_ai.execution_engine.daily_artifacts import write_daily_run_artifact
from trading_ai.reporting import build_react_dashboard_data, write_react_dashboard_data
from trading_ai.watchlist import parse_watchlist
from trading_ai.zerodha_health import ZerodhaHealthChecker


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run a safe end-to-end paper workflow with Zerodha live market data."
    )
    parser.add_argument("--symbols", default="NIFTY,BANKNIFTY")
    parser.add_argument("--instrument-file", default="data/zerodha_instruments.csv")
    parser.add_argument("--refresh-instruments", action="store_true")
    parser.add_argument("--api-key", default=None)
    parser.add_argument("--access-token", default=None)
    parser.add_argument("--base-url", default="https://api.kite.trade")
    parser.add_argument("--journal-file", default="data/temp_zerodha_e2e_journal.jsonl")
    parser.add_argument("--positions-file", default="data/temp_zerodha_e2e_positions.json")
    parser.add_argument("--report-dir", default="reports")
    parser.add_argument(
        "--react-dashboard-data",
        default="nse-dashboard/public/dashboard-data.json",
    )
    parser.add_argument("--stop-loss", type=float, default=1000.0)
    parser.add_argument("--target", type=float, default=2000.0)
    parser.add_argument("--apply-exits", action="store_true")
    parser.add_argument("--no-session-risk-gate", action="store_true")
    parser.add_argument("--max-open-positions", type=int, default=None)
    parser.add_argument("--max-positions-per-symbol", type=int, default=None)
    parser.add_argument("--max-open-risk", type=float, default=None)
    parser.add_argument("--format", choices=["text", "json"], default="text")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    symbols = parse_watchlist(args.symbols)
    api_key = args.api_key or os.getenv("KITE_API_KEY")
    access_token = args.access_token or os.getenv("KITE_ACCESS_TOKEN")
    market_data = MarketDataConfig(
        provider=MarketDataProviderName.ZERODHA,
        instrument_file=args.instrument_file,
        api_key=api_key,
        access_token=access_token,
        base_url=args.base_url,
    )

    health_report = ZerodhaHealthChecker(
        config=market_data,
        symbols=symbols,
        refresh_instruments=args.refresh_instruments,
    ).run()
    print(health_report.to_text())
    if not health_report.ok:
        raise SystemExit(1)

    app_config = AppConfig(
        market_data=market_data,
        journal=JournalConfig(enabled=True, file_path=args.journal_file),
        positions=PositionConfig(enabled=True, file_path=args.positions_file),
    )
    run_config = DailyRunConfig(
        stop_loss=args.stop_loss,
        target=args.target,
        apply_exits=args.apply_exits,
        enforce_session_risk=not args.no_session_risk_gate,
        max_open_positions=args.max_open_positions,
        max_positions_per_symbol=args.max_positions_per_symbol,
        max_open_risk=args.max_open_risk,
    )
    daily_report = DailyPaperRunner(app_config=app_config, run_config=run_config).run(
        symbols
    )

    print("")
    if args.format == "json":
        print(daily_report.to_json())
    else:
        print(daily_report.to_text())

    report_path = write_daily_run_artifact(
        report=daily_report,
        output_dir=args.report_dir,
        output_format=args.format,
    )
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
        provider=MarketDataProviderName.ZERODHA,
        instrument_file=args.instrument_file,
        api_key=api_key,
        access_token=access_token,
        base_url=args.base_url,
    )
    dashboard_path = write_react_dashboard_data(
        dashboard_data,
        args.react_dashboard_data,
    )

    print("")
    print("Safe Zerodha E2E complete. No live broker orders were placed.")
    print(f"Paper journal: {args.journal_file}")
    print(f"Paper positions: {args.positions_file}")
    print(f"Saved report: {report_path}")
    print(f"Refreshed React dashboard data: {dashboard_path}")


if __name__ == "__main__":
    main()
