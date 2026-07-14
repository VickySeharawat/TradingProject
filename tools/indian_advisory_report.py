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

from trading_ai.data_engine.indian_market_data import JsonlAdvisoryObservationStore  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Inspect latest Indian advisory-agent observations without invoking decisions or execution."
    )
    parser.add_argument("--advisory-file", default="data/indian_advisory_observations.jsonl")
    parser.add_argument("--json", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    report = build_report(advisory_file=args.advisory_file)
    print(json.dumps(report, indent=2) if args.json else _format_report(report))


def build_report(*, advisory_file: str) -> dict[str, Any]:
    observations = JsonlAdvisoryObservationStore(advisory_file).read_all()
    latest = {}
    for row in observations:
        symbol = row["symbol"]
        captured_at = datetime.fromisoformat(row["captured_at"])
        if symbol not in latest or captured_at > datetime.fromisoformat(latest[symbol]["captured_at"]):
            latest[symbol] = row
    symbols = {}
    for symbol, row in sorted(latest.items()):
        agents = {
            signal["agent_name"]: {
                "opinion": signal["opinion"],
                "confidence": signal["confidence"],
                "data_status": signal["data_status"],
                "influenced_decision": signal["influenced_decision"],
                "missing_data": signal.get("missing_data", []),
            }
            for signal in row["advisory_signals"]
        }
        status_counts = {
            status: sum(agent["data_status"] == status for agent in agents.values())
            for status in ("complete", "partial", "missing")
        }
        symbols[symbol] = {
            "captured_at": row["captured_at"],
            "technical_history_count": row["features"]["technical_history_count"],
            "volatility_history_count": row["features"]["volatility_history_count"],
            "status_counts": status_counts,
            "agents": agents,
        }
    return {
        "observation_count": len(observations),
        "symbols": symbols,
    }


def _format_report(report: dict[str, Any]) -> str:
    lines = [
        "Indian Advisory Agent Report",
        "============================",
        f"Persisted observations: {report['observation_count']}",
    ]
    if not report["symbols"]:
        lines.append("No advisory observations found.")
        return "\n".join(lines)
    for symbol, summary in report["symbols"].items():
        counts = summary["status_counts"]
        lines.extend(
            [
                "",
                f"{symbol} @ {summary['captured_at']}",
                f"- history: technical={summary['technical_history_count']}, "
                f"volatility={summary['volatility_history_count']}",
                f"- data: complete={counts['complete']}, partial={counts['partial']}, "
                f"missing={counts['missing']}",
            ]
        )
        for agent_name, agent in summary["agents"].items():
            missing = ",".join(agent["missing_data"]) or "none"
            lines.append(
                f"- {agent_name}: opinion={agent['opinion']}, "
                f"confidence={agent['confidence']}, data={agent['data_status']}, "
                f"influenced={agent['influenced_decision']}, missing={missing}"
            )
    return "\n".join(lines)


if __name__ == "__main__":
    main()
