from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import time
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trading_ai.data_engine.advisory_performance import (  # noqa: E402
    AdvisoryPerformanceEvaluator,
    JsonlAgentPerformanceLedgerStore,
    summarize_agent_performance,
)
from trading_ai.data_engine.indian_market_data import (  # noqa: E402
    JsonlAdvisoryObservationStore,
    JsonlOhlcCandleStore,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Evaluate Indian advisory-agent opinions against later replay candles."
    )
    parser.add_argument("--advisory-file", default="data/indian_advisory_observations.jsonl")
    parser.add_argument("--candle-file", default="data/indian_ohlc_candles.jsonl")
    parser.add_argument("--ledger-file", default=None)
    parser.add_argument("--horizon-candles", type=int, default=5)
    parser.add_argument("--flat-threshold-pct", type=float, default=0.0)
    parser.add_argument("--watch-interval-seconds", type=float, default=0.0)
    parser.add_argument("--json", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    while True:
        report = build_report(
            advisory_file=args.advisory_file,
            candle_file=args.candle_file,
            ledger_file=args.ledger_file,
            horizon_candles=args.horizon_candles,
            flat_threshold_pct=args.flat_threshold_pct,
        )
        print(json.dumps(report, indent=2) if args.json else _format_report(report), flush=True)
        if args.watch_interval_seconds <= 0:
            return
        time.sleep(args.watch_interval_seconds)


def build_report(
    *,
    advisory_file: str,
    candle_file: str,
    ledger_file: str | None = None,
    horizon_candles: int = 5,
    flat_threshold_pct: float = 0.0,
) -> dict[str, Any]:
    rows = AdvisoryPerformanceEvaluator(
        horizon_candles=horizon_candles,
        flat_threshold_pct=flat_threshold_pct,
    ).evaluate(
        JsonlAdvisoryObservationStore(advisory_file).read_all(),
        JsonlOhlcCandleStore(candle_file).read_all(),
    )
    if ledger_file:
        JsonlAgentPerformanceLedgerStore(ledger_file).replace(rows)
    return summarize_agent_performance(rows) | {
        "horizon_candles": horizon_candles,
        "flat_threshold_pct": flat_threshold_pct,
        "ledger_file": ledger_file,
    }


def _format_report(report: dict[str, Any]) -> str:
    lines = [
        "Indian Advisory Agent Performance",
        "=================================",
        f"Ledger rows: {report['ledger_rows']}",
        f"Scored rows: {report['scored_rows']}",
        f"Pending horizon: {report['pending_rows']}",
        f"Horizon candles: {report['horizon_candles']}",
    ]
    if not report["agents"]:
        lines.append("No directional advisory rows have matured for scoring.")
        return "\n".join(lines)
    lines.append("")
    lines.append("Agent ranking:")
    for agent, summary in sorted(
        report["agents"].items(),
        key=lambda item: (-item[1]["accuracy_pct"], item[0]),
    ):
        lines.append(
            f"- {agent}: accuracy={summary['accuracy_pct']:.2f}%, "
            f"correct={summary['correct']}/{summary['scored']}"
        )
    return "\n".join(lines)


if __name__ == "__main__":
    main()
