from __future__ import annotations

import argparse
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trading_ai.config import MarketDataConfig, MarketDataProviderName
from trading_ai.dashboard import render_dashboard_html
from trading_ai.data_engine.providers import build_market_data_provider
from trading_ai.execution_engine.exit_rules import ExitRuleConfig, ExitRuleEngine
from trading_ai.execution_engine.journal import TradeJournal
from trading_ai.execution_engine.mark_to_market import MarkToMarketEngine
from trading_ai.execution_engine.position_report import summarize_positions
from trading_ai.execution_engine.positions import PaperPositionStore
from trading_ai.execution_engine.report import summarize_journal
from trading_ai.execution_engine.risk_config_summary import RiskConfigSummary
from trading_ai.execution_engine.session_risk import summarize_session_risk


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate a local paper trading dashboard HTML file.")
    parser.add_argument("--journal-file", default="data/trade_journal.jsonl")
    parser.add_argument("--positions-file", default="data/paper_positions.json")
    parser.add_argument("--output", default="reports/paper_dashboard.html")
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
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    position_store = PaperPositionStore(args.positions_file)
    provider = build_market_data_provider(
        MarketDataConfig(
            provider=MarketDataProviderName(args.provider),
            replay_file=args.replay_file,
            instrument_file=args.instrument_file,
            api_key=args.api_key,
            access_token=args.access_token,
            base_url=args.base_url,
        )
    )
    journal_summary = summarize_journal(TradeJournal(args.journal_file).read_all())
    position_rows = position_store.read_all()
    position_summary = summarize_positions(position_rows)
    mtm_report = MarkToMarketEngine(provider).mark_positions(position_store.open_positions())
    exit_report = ExitRuleEngine(
        ExitRuleConfig(stop_loss=args.stop_loss, target=args.target)
    ).evaluate(mtm_report)
    session_risk = summarize_session_risk(
        journal=journal_summary,
        positions=position_rows,
        mtm=mtm_report,
        stop_loss=args.stop_loss,
    )

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        render_dashboard_html(
            journal=journal_summary,
            positions=position_summary,
            mtm=mtm_report,
            exits=exit_report,
            session_risk=session_risk,
            risk_config=RiskConfigSummary(
                stop_loss=args.stop_loss,
                target=args.target,
                session_risk_gate=not args.no_session_risk_gate,
                max_open_positions=args.max_open_positions,
                max_positions_per_symbol=args.max_positions_per_symbol,
                max_open_risk=args.max_open_risk,
            ),
        ),
        encoding="utf-8",
    )
    print(output)


if __name__ == "__main__":
    main()
