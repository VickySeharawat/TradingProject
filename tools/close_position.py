from __future__ import annotations

import argparse
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trading_ai.config import MarketDataConfig, MarketDataProviderName
from trading_ai.data_engine.providers import build_market_data_provider
from trading_ai.execution_engine.mark_to_market import MarkToMarketEngine
from trading_ai.execution_engine.positions import PaperPositionStore


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Close an open paper position.")
    parser.add_argument("position_id")
    parser.add_argument("--positions-file", default="data/paper_positions.json")
    parser.add_argument("--reason", default="manual_exit")
    parser.add_argument("--realized-pnl", type=float, default=None)
    parser.add_argument("--price-from-market", action="store_true")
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
    if args.realized_pnl is not None and args.price_from_market:
        raise ValueError("Use either --realized-pnl or --price-from-market, not both.")

    position_store = PaperPositionStore(args.positions_file)
    realized_pnl = args.realized_pnl
    if args.price_from_market:
        realized_pnl = calculate_realized_pnl_from_market(args, position_store)

    closed = position_store.close(
        position_id=args.position_id,
        exit_reason=args.reason,
        realized_pnl=realized_pnl,
    )
    realized_text = (
        f" realized_pnl={closed.realized_pnl:.2f}"
        if closed.realized_pnl is not None
        else ""
    )
    print(
        f"Closed {closed.position_id} "
        f"({closed.symbol}, {closed.strategy.value}) "
        f"reason={closed.exit_reason}"
        f"{realized_text}"
    )


def calculate_realized_pnl_from_market(
    args: argparse.Namespace,
    position_store: PaperPositionStore,
) -> float:
    position = _open_position_by_id(position_store, args.position_id)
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
    report = MarkToMarketEngine(provider).mark_positions([position])
    mark = report.positions[0]
    if mark.errors:
        raise ValueError(
            "Cannot calculate realized PnL because pricing errors were found: "
            + " | ".join(mark.errors)
        )
    return mark.unrealized_pnl


def _open_position_by_id(
    position_store: PaperPositionStore,
    position_id: str,
) -> dict:
    matches = [
        position
        for position in position_store.open_positions()
        if position.get("position_id") == position_id
    ]
    if not matches:
        raise ValueError(f"Open paper position not found: {position_id}")
    return matches[0]


if __name__ == "__main__":
    main()
