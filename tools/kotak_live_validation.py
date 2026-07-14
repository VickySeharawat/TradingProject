from __future__ import annotations

import argparse
from dataclasses import asdict
from datetime import datetime
from enum import Enum
import json
from pathlib import Path
import sys
import time
from typing import Any
from urllib.parse import urlencode
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trading_ai.config import (  # noqa: E402
    AppConfig,
    JournalConfig,
    MarketDataConfig,
    MarketDataProviderName,
    PositionConfig,
)
from trading_ai.watchlist import PaperDecisionPipeline  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Validate Kotak live-market readiness and run a no-persistence paper decision."
    )
    parser.add_argument("--base-url", default="http://127.0.0.1:8765")
    parser.add_argument("--symbol", default="BANKNIFTY")
    parser.add_argument("--timeout-seconds", type=float, default=180.0)
    parser.add_argument("--poll-seconds", type=float, default=3.0)
    parser.add_argument("--json", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    report = run_validation(args)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(_format_report(report))
    if report["status"] != "PASS":
        raise SystemExit(1)


def run_validation(args: argparse.Namespace) -> dict[str, Any]:
    started_at = datetime.now().isoformat()
    readiness = _wait_for_readiness(args)
    if not readiness["ready"]:
        return {
            "status": "FAIL",
            "started_at": started_at,
            "completed_at": datetime.now().isoformat(),
            "readiness": readiness,
            "decision": None,
            "errors": readiness.get("errors", []),
        }

    decision = _run_paper_decision(args)
    return {
        "status": "PASS",
        "started_at": started_at,
        "completed_at": datetime.now().isoformat(),
        "readiness": readiness,
        "decision": decision,
        "errors": [],
    }


def _wait_for_readiness(args: argparse.Namespace) -> dict[str, Any]:
    deadline = time.monotonic() + args.timeout_seconds
    last_payload: dict[str, Any] = {}
    while time.monotonic() <= deadline:
        last_payload = _request_json(
            args.base_url,
            "/readiness?"
            + urlencode(
                {
                    "require_banknifty_chain": "true",
                }
            ),
        )
        if last_payload.get("ready"):
            return last_payload
        time.sleep(args.poll_seconds)
    return last_payload or {
        "ready": False,
        "mode": "unknown",
        "errors": ["Kotak readiness endpoint did not return before timeout."],
        "warnings": [],
    }


def _run_paper_decision(args: argparse.Namespace) -> dict[str, Any]:
    config = AppConfig(
        market_data=MarketDataConfig(
            provider=MarketDataProviderName.KOTAK,
            kotak_session_service_url=args.base_url,
        ),
        journal=JournalConfig(enabled=False),
        positions=PositionConfig(enabled=False),
    )
    result = PaperDecisionPipeline(config).run_symbol(args.symbol)
    return _jsonable(asdict(result))


def _request_json(base_url: str, path: str) -> dict[str, Any]:
    request = Request(base_url.rstrip("/") + path, method="GET")
    with urlopen(request, timeout=10) as response:
        return json.loads(response.read().decode("utf-8"))


def _jsonable(value: Any) -> Any:
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: _jsonable(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_jsonable(item) for item in value]
    return value


def _format_report(report: dict[str, Any]) -> str:
    readiness = report["readiness"]
    lines = [
        "Kotak Live Validation",
        "=====================",
        f"Status: {report['status']}",
        f"Mode: {readiness.get('mode', 'unknown')}",
        f"Readiness: {'READY' if readiness.get('ready') else 'BLOCKED'}",
    ]
    if readiness.get("errors"):
        lines.append("Errors:")
        lines.extend(f"- {error}" for error in readiness["errors"])
    if report.get("decision"):
        decision = report["decision"]
        recommendation = decision["recommendation"]
        lines.extend(
            [
                f"Decision status: {decision['status']}",
                f"Message: {decision['message']}",
                f"Strategy: {recommendation['strategy']}",
                f"Confidence: {recommendation['confidence']}",
                f"Persistence: journal=off, positions=off",
            ]
        )
    return "\n".join(lines)


if __name__ == "__main__":
    main()
