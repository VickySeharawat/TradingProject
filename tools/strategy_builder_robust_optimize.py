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
from trading_ai.strategy_builder.historical_features import load_delta_metric_history
from trading_ai.strategy_builder.robust_optimizer import optimize_robust_price_strategy
from trading_ai.strategy_builder.schema import validate_strategy_definition
from trading_ai.strategy_builder.store import StrategyDefinitionStore


def main() -> None:
    parser = argparse.ArgumentParser(description="Robust price/carry Strategy Builder search.")
    parser.add_argument("--candle-file", default="data/research/btcusd_1m_365d.jsonl")
    parser.add_argument("--peer-candle-file", default="data/research/ethusd_1m_365d.jsonl")
    parser.add_argument("--metric-file", default="data/research/delta_btc_eth_metrics_5m_365d.jsonl")
    parser.add_argument("--output", default="reports/strategy_builder/btcusd_robust_carry_research_v3.json")
    parser.add_argument("--strategy-output", default="data/strategy_builder/btcusd_robust_carry_research_v3.json")
    parser.add_argument("--symbol", default="BTCUSD")
    parser.add_argument("--timeframes", default="15m,1h,4h")
    parser.add_argument("--warmup-frames", type=int, default=250)
    parser.add_argument("--finalists", type=int, default=4)
    parser.add_argument("--folds", type=int, default=5)
    parser.add_argument("--save", action="store_true", help="Persist winner as a non-active paper draft.")
    args = parser.parse_args()

    candle_path = Path(args.candle_file)
    peer_path = Path(args.peer_candle_file)
    metric_path = Path(args.metric_file)
    report = optimize_robust_price_strategy(
        JsonlCryptoCandleStore(str(candle_path)).read_all(),
        load_delta_metric_history(metric_path),
        peer_candles=JsonlCryptoCandleStore(str(peer_path)).read_all(),
        symbol=args.symbol,
        timeframes=tuple(value.strip() for value in args.timeframes.split(",") if value.strip()),
        warmup_frames=args.warmup_frames,
        finalists_per_stage=args.finalists,
        fold_count=args.folds,
    )
    strategy = report["strategy"]
    validate_strategy_definition(strategy)
    report["reproducibility"] = {
        "files": {
            str(path): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in (candle_path, peer_path, metric_path)
        },
        "no_unseen_holdout_claim": True,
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
        "saved_as_draft": bool(args.save),
        "selection": report["selection"],
        "search": {key: value for key, value in report["search"].items() if key != "top_candidates"},
        "output": str(output),
    }, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
