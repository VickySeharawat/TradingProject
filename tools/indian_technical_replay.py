from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trading_ai.data_engine.indian_market_data import JsonlOhlcCandleStore  # noqa: E402
from trading_ai.data_engine.technical_replay import CandleTechnicalReplayValidator  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Validate advisory technical indicators by replaying persisted Indian OHLC candles."
    )
    parser.add_argument("--candle-file", default="data/indian_ohlc_candles.jsonl")
    parser.add_argument(
        "--bucket-size",
        action="append",
        default=[],
        metavar="SYMBOL=VALUE",
        help="Override a fixed close-price volume-profile bucket size.",
    )
    parser.add_argument("--json", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    report = CandleTechnicalReplayValidator(
        volume_profile_bucket_sizes=_bucket_sizes(args.bucket_size)
    ).validate(
        JsonlOhlcCandleStore(args.candle_file).read_all()
    )
    print(json.dumps(report, indent=2) if args.json else _format_report(report))


def _format_report(report: dict[str, Any]) -> str:
    lines = [
        "Indian Technical Candle Replay",
        "==============================",
    ]
    if not report["symbols"]:
        lines.append("No completed candles found.")
        return "\n".join(lines)
    for symbol, summary in report["symbols"].items():
        ready = ", ".join(
            indicator
            for indicator, available in summary["ready_indicators"].items()
            if available
        ) or "none"
        lines.append(
            f"- {symbol}: candles={summary['candle_count']}, "
            f"deterministic={summary['deterministic']}, "
            f"fully_warmed={summary['fully_warmed']}, ready={ready}, "
            f"duplicates={summary['duplicate_intervals']}, "
            f"mixed_intervals={summary['mixed_intervals']}, "
            f"promotion_ready={summary['promotion_ready']}"
        )
        profile = summary["volume_profile"]
        lines.append(
            f"  volume_profile: bucket={profile['bucket_size']}, "
            f"poc={profile['point_of_control']}, lvn={profile['low_volume_node']}, "
            f"value_area={profile['value_area_low']}..{profile['value_area_high']}, "
            f"latest={profile['latest_price_location']}"
        )
        sessions = summary["session_volume_profiles"]
        lines.append(
            f"  session_profiles: completed={len(sessions['completed_sessions'])}, "
            f"value_migration={sessions['value_migration']}, "
            f"expiry_policy={sessions['expiry_transition_policy']}"
        )
        lines.extend(f"  blocker: {blocker}" for blocker in summary["promotion_blockers"])
    return "\n".join(lines)


def _bucket_sizes(values: list[str]) -> dict[str, float]:
    sizes = {}
    for value in values:
        symbol, separator, size = value.partition("=")
        if not separator or not symbol.strip():
            raise ValueError(f"Invalid bucket-size override: {value}. Use SYMBOL=VALUE.")
        parsed = float(size)
        if parsed <= 0:
            raise ValueError("Bucket size must be greater than zero.")
        sizes[symbol.strip().upper()] = parsed
    return sizes


if __name__ == "__main__":
    main()
