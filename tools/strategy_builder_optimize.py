from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trading_ai.crypto_candle_capture import JsonlCryptoCandleStore
from trading_ai.strategy_builder.price_optimizer import optimize_price_strategy
from trading_ai.strategy_builder.schema import validate_strategy_definition
from trading_ai.strategy_builder.store import StrategyDefinitionStore


def main() -> None:
    parser = argparse.ArgumentParser(description="Leakage-safe Strategy Builder search.")
    parser.add_argument("--candle-file", default="data/research/btcusd_1m_365d.jsonl")
    parser.add_argument("--output", default="reports/strategy_builder/btcusd_price_aware_research_v2.json")
    parser.add_argument("--strategy-output", default="data/strategy_builder/btcusd_price_aware_research_v2.json")
    parser.add_argument("--symbol", default="BTCUSD")
    parser.add_argument("--timeframes", default="15m,1h,4h")
    parser.add_argument("--warmup-frames", type=int, default=250)
    parser.add_argument("--save", action="store_true", help="Persist the winner as a non-active draft.")
    args = parser.parse_args()

    candle_path = Path(args.candle_file)
    candles = JsonlCryptoCandleStore(str(candle_path)).read_all()
    report = optimize_price_strategy(
        candles,
        symbol=args.symbol,
        timeframes=tuple(item.strip() for item in args.timeframes.split(",") if item.strip()),
        warmup_frames=args.warmup_frames,
    )
    strategy = report["strategy"]
    validate_strategy_definition(strategy)
    report["reproducibility"] = {
        "candle_file": str(candle_path),
        "candle_sha256": hashlib.sha256(candle_path.read_bytes()).hexdigest(),
        "selection_frozen_before_final_holdout": True,
    }
    output = Path(args.output)
    strategy_output = Path(args.strategy_output)
    output.parent.mkdir(parents=True, exist_ok=True)
    strategy_output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    strategy_output.write_text(json.dumps(strategy, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    if args.save:
        StrategyDefinitionStore().upsert(strategy, activate_for_market=False)
    print(json.dumps({
        "strategy": strategy["name"],
        "saved": bool(args.save),
        "development": report["development"],
        "final_holdout": report["final_holdout"],
        "target": report["target"],
        "output": str(output),
    }, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
