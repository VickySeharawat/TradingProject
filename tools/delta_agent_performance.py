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

from trading_ai.crypto_advisory_performance import (  # noqa: E402
    CryptoAdvisoryPerformanceEvaluator,
    JsonlCryptoAgentPerformanceLedgerStore,
    summarize_crypto_agent_performance,
)
from trading_ai.crypto_intelligence_capture import JsonlCryptoIntelligenceStore  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Evaluate isolated Delta crypto advisory opinions against later observations."
    )
    parser.add_argument("--observation-file", default="data/delta_intelligence_observations.jsonl")
    parser.add_argument("--ledger-file", default="data/delta_agent_performance.jsonl")
    parser.add_argument("--horizon-observations", type=int, default=12)
    parser.add_argument("--flat-threshold-pct", type=float, default=0.0)
    parser.add_argument("--watch-interval-seconds", type=float, default=0.0)
    parser.add_argument("--json", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    while True:
        report = build_report(
            observation_file=args.observation_file,
            ledger_file=args.ledger_file,
            horizon_observations=args.horizon_observations,
            flat_threshold_pct=args.flat_threshold_pct,
        )
        print(json.dumps(report, indent=2) if args.json else _format_report(report), flush=True)
        if args.watch_interval_seconds <= 0:
            return
        time.sleep(args.watch_interval_seconds)


def build_report(
    *,
    observation_file: str,
    ledger_file: str,
    horizon_observations: int = 12,
    flat_threshold_pct: float = 0.0,
) -> dict[str, Any]:
    rows = CryptoAdvisoryPerformanceEvaluator(
        horizon_observations=horizon_observations,
        flat_threshold_pct=flat_threshold_pct,
    ).evaluate(JsonlCryptoIntelligenceStore(observation_file).read_all())
    JsonlCryptoAgentPerformanceLedgerStore(ledger_file).replace(rows)
    return summarize_crypto_agent_performance(rows) | {
        "horizon_observations": horizon_observations,
        "flat_threshold_pct": flat_threshold_pct,
        "ledger_file": ledger_file,
    }


def _format_report(report: dict[str, Any]) -> str:
    return (
        "Delta Crypto Advisory Agent Performance\n"
        "=======================================\n"
        f"Ledger rows: {report['ledger_rows']}\n"
        f"Scored rows: {report['scored_rows']}\n"
        f"Pending horizon: {report['pending_rows']}\n"
        f"Horizon observations: {report['horizon_observations']}"
    )


if __name__ == "__main__":
    main()
