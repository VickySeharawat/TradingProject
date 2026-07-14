from __future__ import annotations

import argparse
from datetime import datetime
import json
from pathlib import Path
import sys
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trading_ai.data_engine.indian_market_data import (  # noqa: E402
    JsonlAdvisoryObservationStore,
    JsonlDepthSnapshotStore,
    JsonlNormalizedTickStore,
    JsonlOhlcCandleStore,
    JsonlOptionChainStore,
)
from trading_ai.data_engine.breadth import JsonlMarketBreadthStore  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Inspect Indian paper-only capture JSONL files without invoking decisions or execution."
    )
    parser.add_argument("--tick-file", default="data/indian_normalized_ticks.jsonl")
    parser.add_argument("--candle-file", default="data/indian_ohlc_candles.jsonl")
    parser.add_argument("--option-chain-file", default="data/indian_option_chains.jsonl")
    parser.add_argument("--advisory-file", default="data/indian_advisory_observations.jsonl")
    parser.add_argument("--depth-file", default="data/nse_depth_history.jsonl")
    parser.add_argument("--breadth-file", default="data/nse_breadth_history.jsonl")
    parser.add_argument("--max-age-seconds", type=float, default=30.0)
    parser.add_argument("--json", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    report = build_report(
        tick_file=args.tick_file,
        candle_file=args.candle_file,
        option_chain_file=args.option_chain_file,
        advisory_file=args.advisory_file,
        depth_file=args.depth_file,
        breadth_file=args.breadth_file,
        max_age_seconds=args.max_age_seconds,
    )
    print(json.dumps(report, indent=2) if args.json else _format_report(report))


def build_report(
    *,
    tick_file: str,
    candle_file: str,
    option_chain_file: str,
    advisory_file: str,
    depth_file: str | None = None,
    breadth_file: str | None = None,
    max_age_seconds: float,
    now: datetime | None = None,
) -> dict[str, Any]:
    checked_at = now or datetime.now()
    ticks = JsonlNormalizedTickStore(tick_file).read_all()
    candles = JsonlOhlcCandleStore(candle_file).read_all()
    chains = JsonlOptionChainStore(option_chain_file).read_all()
    observations = JsonlAdvisoryObservationStore(advisory_file).read_all()
    depth_rows = JsonlDepthSnapshotStore(depth_file).read_all() if depth_file else []
    breadth_rows = JsonlMarketBreadthStore(breadth_file).read_all() if breadth_file else []

    latest_tick_by_symbol = _latest_by(ticks, lambda row: row.symbol, lambda row: row.timestamp)
    latest_chain_by_underlying = _latest_by(
        chains,
        lambda row: row.snapshot.underlying,
        lambda row: row.captured_at,
    )
    latest_observation_by_symbol = _latest_by(
        observations,
        lambda row: row["symbol"],
        lambda row: datetime.fromisoformat(row["captured_at"]),
    )

    symbols = {}
    for symbol, tick in latest_tick_by_symbol.items():
        age_seconds = _age_seconds(tick.timestamp, checked_at)
        symbol_candles = [candle for candle in candles if candle.symbol == symbol]
        observation = latest_observation_by_symbol.get(symbol)
        advisory_signals = observation["advisory_signals"] if observation else []
        symbols[symbol] = {
            "latest_tick_at": tick.timestamp.isoformat(),
            "latest_price": tick.last_price,
            "tick_age_seconds": round(age_seconds, 3),
            "fresh": age_seconds <= max_age_seconds,
            "completed_candles": len(symbol_candles),
            "advisory_observations": sum(1 for row in observations if row["symbol"] == symbol),
            "advisory_agents": len(advisory_signals),
            "advisory_agents_with_data": sum(
                1 for signal in advisory_signals if signal["data_status"] != "missing"
            ),
        }

    option_chains = {}
    for underlying, capture in latest_chain_by_underlying.items():
        chain = capture.snapshot
        total_depth_quantity = sum(
            sum(depth.values())
            for depth in (
                chain.call_bid_quantity,
                chain.put_bid_quantity,
                chain.call_ask_quantity,
                chain.put_ask_quantity,
            )
        )
        option_chains[underlying] = {
            "latest_capture_at": capture.captured_at.isoformat(),
            "expiry": chain.expiry,
            "strike_count": len(set(chain.call_oi) | set(chain.put_oi)),
            "best_level_depth_available": total_depth_quantity > 0,
            "total_best_level_depth_quantity": total_depth_quantity,
            "iv_maps_available": bool(chain.call_iv or chain.put_iv),
        }

    latest_depth_at = max((row.timestamp for row in depth_rows), default=None)
    latest_breadth_at = max(
        (datetime.fromisoformat(row["timestamp"]) for row in breadth_rows),
        default=None,
    )
    quality = {
        "tick_symbols": len(symbols),
        "fresh_tick_symbols": sum(row["fresh"] for row in symbols.values()),
        "option_chains": len(option_chains),
        "depth_rows": len(depth_rows),
        "depth_age_seconds": (
            round(_age_seconds(latest_depth_at, checked_at), 3)
            if latest_depth_at
            else None
        ),
        "breadth_rows": len(breadth_rows),
        "breadth_age_seconds": (
            round(_age_seconds(latest_breadth_at, checked_at), 3)
            if latest_breadth_at
            else None
        ),
        "latest_breadth_coverage": (
            int(breadth_rows[-1].get("constituent_count", 0)) if breadth_rows else 0
        ),
        "latest_breadth_coverage_pct": (
            float(breadth_rows[-1].get("coverage_pct", 0.0)) if breadth_rows else 0.0
        ),
    }
    quality["depth_fresh"] = (
        quality["depth_age_seconds"] is not None
        and quality["depth_age_seconds"] <= max_age_seconds
    )
    quality["breadth_fresh"] = (
        quality["breadth_age_seconds"] is not None
        and quality["breadth_age_seconds"] <= max_age_seconds
    )
    quality["status"] = (
        "healthy"
        if quality["tick_symbols"]
        and quality["fresh_tick_symbols"] == quality["tick_symbols"]
        and quality["depth_fresh"]
        and quality["breadth_fresh"]
        and quality["latest_breadth_coverage_pct"] >= 80
        else "degraded"
    )

    return {
        "checked_at": checked_at.isoformat(),
        "max_age_seconds": max_age_seconds,
        "symbols": symbols,
        "option_chains": option_chains,
        "quality": quality,
    }


def _latest_by(rows, key, timestamp):
    latest = {}
    for row in rows:
        row_key = key(row)
        if row_key not in latest or timestamp(row) > timestamp(latest[row_key]):
            latest[row_key] = row
    return latest


def _age_seconds(timestamp: datetime, now: datetime) -> float:
    if timestamp.tzinfo is not None and now.tzinfo is None:
        now = now.astimezone(timestamp.tzinfo)
    elif timestamp.tzinfo is None and now.tzinfo is not None:
        now = now.replace(tzinfo=None)
    return max(0.0, (now - timestamp).total_seconds())


def _format_report(report: dict[str, Any]) -> str:
    lines = [
        "Indian Capture Report",
        "=====================",
        f"Checked at: {report['checked_at']}",
        f"Freshness limit: {report['max_age_seconds']}s",
        "",
        "Symbols",
    ]
    for symbol, summary in report["symbols"].items():
        lines.append(
            f"- {symbol}: price={summary['latest_price']}, fresh={summary['fresh']}, "
            f"age={summary['tick_age_seconds']}s, candles={summary['completed_candles']}, "
            f"advisory={summary['advisory_agents_with_data']}/{summary['advisory_agents']}"
        )
    lines.append("")
    lines.append("Option Chains")
    for underlying, summary in report["option_chains"].items():
        lines.append(
            f"- {underlying}: expiry={summary['expiry']}, strikes={summary['strike_count']}, "
            f"depth={summary['best_level_depth_available']}, iv={summary['iv_maps_available']}"
        )
    lines.append("")
    lines.append("Data Quality")
    quality = report["quality"]
    lines.append(
        f"- status={quality['status']}, fresh symbols="
        f"{quality['fresh_tick_symbols']}/{quality['tick_symbols']}, "
        f"depth rows={quality['depth_rows']}, breadth rows={quality['breadth_rows']}, "
        f"breadth coverage={quality['latest_breadth_coverage']}"
    )
    return "\n".join(lines)


if __name__ == "__main__":
    main()
