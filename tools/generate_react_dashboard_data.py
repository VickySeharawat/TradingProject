from __future__ import annotations

import argparse
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trading_ai.config import MarketDataProviderName
from trading_ai.reporting import build_react_dashboard_data, write_react_dashboard_data


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate data for the React dashboard.")
    parser.add_argument("--journal-file", default="data/trade_journal.jsonl")
    parser.add_argument("--positions-file", default="data/paper_positions.json")
    parser.add_argument("--reports-dir", default="reports")
    parser.add_argument("--output", default="nse-dashboard/public/dashboard-data.json")
    parser.add_argument("--stop-loss", type=float, default=1000.0)
    parser.add_argument("--target", type=float, default=2000.0)
    parser.add_argument("--no-session-risk-gate", action="store_true")
    parser.add_argument("--max-open-positions", type=int, default=None)
    parser.add_argument("--max-positions-per-symbol", type=int, default=None)
    parser.add_argument("--max-open-risk", type=float, default=None)
    parser.add_argument(
        "--provider",
        default=MarketDataProviderName.MOCK.value,
        choices=[provider.value for provider in MarketDataProviderName],
    )
    parser.add_argument("--replay-file", default=None)
    parser.add_argument("--instrument-file", default="data/zerodha_instruments.csv")
    parser.add_argument("--api-key", default=None)
    parser.add_argument("--access-token", default=None)
    parser.add_argument("--base-url", default="https://api.kite.trade")
    parser.add_argument("--agent-performance-file", default=None)
    parser.add_argument(
        "--crypto-decision-report-file",
        default="reports/crypto_real_decision_validation.json",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    data = build_react_dashboard_data(
        journal_file=args.journal_file,
        positions_file=args.positions_file,
        reports_dir=args.reports_dir,
        stop_loss=args.stop_loss,
        target=args.target,
        session_risk_gate=not args.no_session_risk_gate,
        max_open_positions=args.max_open_positions,
        max_positions_per_symbol=args.max_positions_per_symbol,
        max_open_risk=args.max_open_risk,
        provider=MarketDataProviderName(args.provider),
        replay_file=args.replay_file,
        instrument_file=args.instrument_file,
        api_key=args.api_key,
        access_token=args.access_token,
        base_url=args.base_url,
        agent_performance_file=args.agent_performance_file,
        crypto_decision_report_file=args.crypto_decision_report_file,
    )
    output = write_react_dashboard_data(data, args.output)
    print(output)


if __name__ == "__main__":
    main()
