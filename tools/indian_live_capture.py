from __future__ import annotations

import argparse
from dataclasses import asdict
from datetime import datetime
import json
from pathlib import Path
import sys
import time
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trading_ai.config import MarketDataConfig, MarketDataProviderName  # noqa: E402
from trading_ai.agents.advisory import AdvisoryBrain  # noqa: E402
from trading_ai.data_engine.feature_engine import FeatureEngine  # noqa: E402
from trading_ai.data_engine.advisory_performance import (  # noqa: E402
    JsonlAgentPerformanceLedgerStore,
    summarize_agent_performance,
)
from trading_ai.data_engine.indian_market_data import (  # noqa: E402
    IndianExchangeSessionPolicy,
    IndianMarketDataEngine,
    JsonlAdvisoryObservationStore,
    JsonlDepthSnapshotStore,
    JsonlNormalizedTickStore,
    JsonlOhlcCandleStore,
    JsonlOptionChainStore,
)
from trading_ai.data_engine.providers import build_market_data_provider  # noqa: E402


SUPPORTED_PROVIDERS = (
    MarketDataProviderName.MOCK,
    MarketDataProviderName.REPLAY,
    MarketDataProviderName.KOTAK,
    MarketDataProviderName.ZERODHA,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Capture Indian-market normalized ticks and completed OHLC candles without running trading decisions."
    )
    parser.add_argument(
        "--provider",
        choices=[provider.value for provider in SUPPORTED_PROVIDERS],
        default=MarketDataProviderName.KOTAK.value,
    )
    parser.add_argument("--watchlist", default="NIFTY,BANKNIFTY,FINNIFTY")
    parser.add_argument("--iterations", type=int, default=1, help="0 runs until stopped.")
    parser.add_argument("--interval-seconds", type=float, default=5.0)
    parser.add_argument("--candle-interval-seconds", type=int, default=60)
    parser.add_argument("--stale-max-age-seconds", type=float, default=30.0)
    parser.add_argument("--tick-file", default="data/indian_normalized_ticks.jsonl")
    parser.add_argument("--candle-file", default="data/indian_ohlc_candles.jsonl")
    parser.add_argument("--option-chain-file", default="data/indian_option_chains.jsonl")
    parser.add_argument("--depth-file", default="data/nse_depth_history.jsonl")
    parser.add_argument("--advisory-file", default="data/indian_advisory_observations.jsonl")
    parser.add_argument(
        "--agent-performance-file",
        default="data/nse_agent_performance_20260602.jsonl",
    )
    parser.add_argument("--replay-file")
    parser.add_argument("--kotak-session-service-url", default="http://127.0.0.1:8765")
    parser.add_argument("--no-session-aware-stale-guard", action="store_true")
    parser.add_argument("--no-hydrate-feature-history", action="store_true")
    parser.add_argument("--candle-feature-history-file", default=None)
    parser.add_argument("--holiday-file", default="data/nse_holidays.json")
    parser.add_argument("--json", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    report = run_capture(args)
    print(json.dumps(report, default=_json_default, indent=2) if args.json else _format_report(report))


def run_capture(args: argparse.Namespace) -> dict[str, Any]:
    provider_name = MarketDataProviderName(args.provider)
    provider = build_market_data_provider(
        MarketDataConfig(
            provider=provider_name,
            replay_file=args.replay_file,
            kotak_session_service_url=args.kotak_session_service_url,
        )
    )
    symbols = [symbol.strip() for symbol in args.watchlist.split(",") if symbol.strip()]
    tick_store = JsonlNormalizedTickStore(args.tick_file)
    engine = IndianMarketDataEngine(
        provider,
        candle_interval_seconds=args.candle_interval_seconds,
        stale_feed_max_age_seconds=args.stale_max_age_seconds,
        session_aware_stale_guard=not args.no_session_aware_stale_guard,
        holiday_file=args.holiday_file,
        tick_store=tick_store,
        candle_store=JsonlOhlcCandleStore(args.candle_file),
        option_chain_store=JsonlOptionChainStore(args.option_chain_file),
        depth_store=JsonlDepthSnapshotStore(args.depth_file),
    )
    holiday_policy = (
        IndianExchangeSessionPolicy.from_json_file(args.holiday_file)
        if args.holiday_file
        else None
    )
    feature_engine = FeatureEngine(
        exchange_closed_dates=holiday_policy.closed_dates if holiday_policy else frozenset(),
        exchange_holiday_calendar_configured=holiday_policy is not None,
    )
    hydrated_ticks = []
    hydrated_candles = []
    if not args.no_hydrate_feature_history:
        if args.candle_feature_history_file:
            hydrated_candles = JsonlOhlcCandleStore(args.candle_feature_history_file).read_all()
            feature_engine.prime([candle.to_snapshot() for candle in hydrated_candles])
        hydrated_ticks = [
            tick
            for tick in tick_store.read_all()
            if tick.symbol in symbols
        ]
        feature_engine.prime([tick.to_snapshot() for tick in hydrated_ticks])
    advisory_store = JsonlAdvisoryObservationStore(args.advisory_file)
    advisory_brain = AdvisoryBrain()
    performance_file = getattr(args, "agent_performance_file", None)
    if performance_file:
        advisory_brain.update_reliability(
            summarize_agent_performance(
                JsonlAgentPerformanceLedgerStore(performance_file).read_all()
            )
        )
    advisory_brain.prime(advisory_store.read_all())
    iterations = []
    iteration = 1
    while args.iterations <= 0 or iteration <= args.iterations:
        rows = []
        errors = {}
        for symbol in symbols:
            try:
                context = engine.get_latest_context(symbol)
                candle = engine.candles.current(symbol)
                features = feature_engine.build(context)
                advisory_signals = advisory_brain.analyze(context, features)
                advisory_store.append(
                    captured_at=context.snapshot.timestamp,
                    features=features,
                    advisory_signals=advisory_signals,
                )
                rows.append(
                    {
                        "symbol": symbol,
                        "timestamp": context.snapshot.timestamp,
                        "last_price": context.snapshot.last_price,
                        "current_candle": asdict(candle) if candle else None,
                        "advisory_observations": len(advisory_signals),
                    }
                )
            except Exception as exc:
                errors[symbol] = str(exc)
        iterations.append(
            {
                "iteration": iteration,
                "captured_at": datetime.now(),
                "snapshots": rows,
                "errors": errors,
            }
        )
        iteration += 1
        if args.iterations <= 0 or iteration <= args.iterations:
            time.sleep(args.interval_seconds)
    return {
        "provider": provider_name.value,
        "symbols": symbols,
        "tick_file": args.tick_file,
        "candle_file": args.candle_file,
        "option_chain_file": args.option_chain_file,
        "depth_file": args.depth_file,
        "advisory_file": args.advisory_file,
        "feature_history_hydrated_ticks": len(hydrated_ticks),
        "feature_history_hydrated_candles": len(hydrated_candles),
        "iterations": iterations,
    }


def _format_report(report: dict[str, Any]) -> str:
    lines = [
        "Indian Market Capture",
        "=====================",
        f"Provider: {report['provider']}",
        f"Symbols: {', '.join(report['symbols'])}",
        f"Tick file: {report['tick_file']}",
        f"Candle file: {report['candle_file']}",
        f"Option-chain file: {report['option_chain_file']}",
        f"Depth file: {report['depth_file']}",
        f"Advisory file: {report['advisory_file']}",
        f"Feature history hydrated ticks: {report['feature_history_hydrated_ticks']}",
        f"Feature history hydrated candles: {report['feature_history_hydrated_candles']}",
    ]
    for iteration in report["iterations"]:
        lines.extend(
            [
                "",
                f"Iteration {iteration['iteration']}",
                f"Captured snapshots: {len(iteration['snapshots'])}",
                f"Errors: {len(iteration['errors'])}",
            ]
        )
        lines.extend(
            f"- {row['symbol']}: {row['last_price']}"
            for row in iteration["snapshots"]
        )
        lines.extend(
            f"- {symbol}: {error}"
            for symbol, error in iteration["errors"].items()
        )
    return "\n".join(lines)


def _json_default(value):
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


if __name__ == "__main__":
    main()
