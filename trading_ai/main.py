import argparse

from trading_ai.config import (
    AppConfig,
    ExecutionBrokerName,
    ExecutionConfig,
    JournalConfig,
    MarketDataConfig,
    MarketDataProviderName,
    PositionConfig,
    default_config,
)
from trading_ai.models import PaperExecutionResult
from trading_ai.watchlist import PaperDecisionPipeline, WatchlistRunResult, parse_watchlist


def run_once(config: AppConfig | None = None, symbol: str = "BANKNIFTY") -> PaperExecutionResult:
    result = PaperDecisionPipeline(config or default_config()).run_symbol(symbol)
    print(result.to_json())
    return result


def run_watchlist(
    config: AppConfig | None = None,
    symbols: list[str] | None = None,
) -> WatchlistRunResult:
    watchlist = symbols or ["NIFTY", "BANKNIFTY", "FINNIFTY"]
    result = PaperDecisionPipeline(config or default_config()).run_watchlist(watchlist)
    print(result.to_json())
    return result


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run one paper-trading MVP decision.")
    parser.add_argument("--symbol", default="BANKNIFTY")
    parser.add_argument(
        "--watchlist",
        default=None,
        help="Comma-separated symbols. When set, runs all symbols in one pass.",
    )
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
    return parser.parse_args()


def config_from_args(args: argparse.Namespace) -> AppConfig:
    return AppConfig(
        market_data=MarketDataConfig(
            provider=MarketDataProviderName(args.provider),
            replay_file=args.replay_file,
            instrument_file=args.instrument_file,
            api_key=args.api_key,
            access_token=args.access_token,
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


if __name__ == "__main__":
    cli_args = parse_args()
    app_config = config_from_args(cli_args)
    if cli_args.watchlist:
        run_watchlist(config=app_config, symbols=parse_watchlist(cli_args.watchlist))
    else:
        run_once(config=app_config, symbol=cli_args.symbol)
