from __future__ import annotations

import argparse
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trading_ai.config import MarketDataConfig, MarketDataProviderName
from trading_ai.data_engine.providers import build_market_data_provider
from trading_ai.execution_engine.exit_rules import ExitRuleConfig, ExitRuleEngine
from trading_ai.execution_engine.mark_to_market import MarkToMarketEngine
from trading_ai.execution_engine.positions import PaperPositionStore


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Evaluate paper stop-loss/target exits.")
    parser.add_argument("--positions-file", default="data/paper_positions.json")
    parser.add_argument("--stop-loss", type=float, required=True)
    parser.add_argument("--target", type=float, required=True)
    parser.add_argument("--apply", action="store_true")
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
    parser.add_argument("--format", choices=["text", "json"], default="text")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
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
    position_store = PaperPositionStore(args.positions_file)
    mtm_report = MarkToMarketEngine(provider).mark_positions(position_store.open_positions())
    engine = ExitRuleEngine(
        ExitRuleConfig(
            stop_loss=args.stop_loss,
            target=args.target,
        )
    )
    report = (
        engine.apply(mtm_report, position_store)
        if args.apply
        else engine.evaluate(mtm_report)
    )
    if args.format == "json":
        print(report.to_json())
    else:
        print(report.to_text())


if __name__ == "__main__":
    main()
