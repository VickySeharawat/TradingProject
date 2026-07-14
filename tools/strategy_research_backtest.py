from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trading_ai.crypto_candle_capture import JsonlCryptoCandleStore  # noqa: E402
from trading_ai.strategy_builder.research import (  # noqa: E402
    candle_integrity_report,
    candles_for_first_days,
    run_declared_stress_cases,
    run_research_protocol,
)
from trading_ai.strategy_builder.schema import validate_strategy_definition  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the frozen Strategy Builder research protocol.")
    parser.add_argument("--strategy-file", required=True)
    parser.add_argument("--candle-file", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--symbol", default="BTCUSD")
    parser.add_argument("--warmup-frames", type=int, default=200)
    parser.add_argument("--minimum-days", type=float, default=175.0)
    parser.add_argument("--smoke-days", type=int, default=0)
    parser.add_argument("--stress", action="store_true")
    parser.add_argument("--allow-incomplete", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    strategy_path = Path(args.strategy_file)
    candle_path = Path(args.candle_file)
    strategy = validate_strategy_definition(json.loads(strategy_path.read_text(encoding="utf-8-sig")))
    candles = JsonlCryptoCandleStore(str(candle_path)).read_all()
    if args.smoke_days > 0:
        candles = candles_for_first_days(candles, symbol=args.symbol, days=args.smoke_days)
    integrity = candle_integrity_report(candles, symbol=args.symbol)
    if not args.allow_incomplete:
        if not integrity.get("passed"):
            raise SystemExit(f"Candle integrity gate failed: {json.dumps(integrity, sort_keys=True)}")
        if float(integrity.get("duration_days") or 0.0) < args.minimum_days:
            raise SystemExit(
                f"Candle duration gate failed: {integrity.get('duration_days')} < {args.minimum_days} days"
            )
    report = run_research_protocol(
        strategy,
        candles,
        symbol=args.symbol,
        warmup_frames=args.warmup_frames,
    )
    report["reproducibility"] = {
        "strategy_file": str(strategy_path),
        "strategy_sha256": hashlib.sha256(strategy_path.read_bytes()).hexdigest(),
        "candle_file": str(candle_path),
        "candle_sha256": hashlib.sha256(candle_path.read_bytes()).hexdigest(),
        "smoke_days": args.smoke_days,
    }
    if args.stress:
        report["stress_cases"] = run_declared_stress_cases(
            strategy,
            candles,
            symbol=args.symbol,
            warmup_frames=args.warmup_frames,
        )
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({
        "output": str(output),
        "integrity": report["integrity"],
        "historical": report["historical"]["metrics"],
        "out_of_sample": report["out_of_sample"]["metrics"],
        "walk_forward_stable": report["walk_forward"]["stable"],
        "research_checks": report["research_checks"],
    }, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
