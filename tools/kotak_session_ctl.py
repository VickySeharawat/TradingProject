from __future__ import annotations

import argparse
from getpass import getpass
import json
from pathlib import Path
import sys
from urllib.error import HTTPError
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Control the localhost Kotak session service.")
    parser.add_argument("--base-url", default="http://127.0.0.1:8765")
    subparsers = parser.add_subparsers(dest="command", required=True)

    login = subparsers.add_parser("login")
    login.add_argument("--totp", default=None)

    subparsers.add_parser("health")
    subparsers.add_parser("overview")
    subparsers.add_parser("quotes")
    readiness = subparsers.add_parser("readiness")
    readiness.add_argument("--require-banknifty-chain", action="store_true")
    subparsers.add_parser("shutdown")

    paper_once = subparsers.add_parser("paper-once")
    paper_once.add_argument("--watchlist", default="BANKNIFTY")
    paper_once.add_argument("--interval-seconds", type=float, default=60.0)
    paper_once.add_argument("--kotak-session-service-url", default=None)
    paper_once.add_argument("--indian-replay-store-file", default="data/nse_live_ticks.jsonl")
    paper_once.add_argument("--indian-candle-store-file", default="data/nse_live_candles.jsonl")
    paper_once.add_argument("--indian-depth-store-file", default="data/nse_depth_history.jsonl")
    paper_once.add_argument("--indian-breadth-history-file", default="data/nse_breadth_history.jsonl")
    paper_once.add_argument("--indian-feature-history-file", default="data/nse_live_ticks.jsonl")
    paper_once.add_argument(
        "--indian-candle-feature-history-file",
        default="data/indian_ohlc_candles.jsonl",
    )
    paper_once.add_argument("--indian-advisory-history-file", default=None)
    paper_once.add_argument("--stop-loss", type=float, default=1000.0)
    paper_once.add_argument("--target", type=float, default=2000.0)
    paper_once.add_argument("--max-open-positions", type=int, default=3)
    paper_once.add_argument("--max-positions-per-symbol", type=int, default=1)
    paper_once.add_argument("--max-open-risk", type=float, default=3000.0)
    paper_once.add_argument("--journal-file", default="data/nse_trade_journal.jsonl")
    paper_once.add_argument("--positions-file", default="data/nse_paper_positions.json")
    paper_once.add_argument("--refresh-react-dashboard", action="store_true")
    paper_once.add_argument("--react-dashboard-data", default="nse-dashboard/public/dashboard-data.json")
    paper_once.add_argument("--agent-performance-file", default=None)

    option_chain = subparsers.add_parser("option-chain")
    option_chain.add_argument("underlying")

    discover_chain = subparsers.add_parser("discover-option-chain")
    discover_chain.add_argument("underlying")
    discover_chain.add_argument("spot_instrument_token")
    discover_chain.add_argument("--strikes-each-side", type=int, default=2)

    search = subparsers.add_parser("search")
    search.add_argument("exchange_segment")
    search.add_argument("symbol")

    for name in ["subscribe", "unsubscribe"]:
        subscription = subparsers.add_parser(name)
        subscription.add_argument("exchange_segment")
        subscription.add_argument("instrument_token")
        subscription.add_argument("--index", action="store_true")
        subscription.add_argument("--depth", action="store_true")

    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.command == "health":
        response = _request(args.base_url, "/health")
    elif args.command == "overview":
        response = _request(args.base_url, "/overview")
    elif args.command == "quotes":
        response = _request(args.base_url, "/quotes")
    elif args.command == "readiness":
        query = f"?require_banknifty_chain={str(args.require_banknifty_chain).lower()}"
        response = _request(args.base_url, "/readiness" + query)
    elif args.command == "paper-once":
        response = _run_paper_once(args)
    elif args.command == "option-chain":
        response = _request(args.base_url, f"/option-chain/{args.underlying}")
    elif args.command == "discover-option-chain":
        response = _request(
            args.base_url,
            "/discover-option-chain",
            {
                "underlying": args.underlying,
                "spot_instrument_token": args.spot_instrument_token,
                "strikes_each_side": args.strikes_each_side,
            },
        )
    elif args.command == "login":
        response = _request(
            args.base_url,
            "/login",
            {"totp": args.totp or getpass("Kotak TOTP: ")},
        )
    elif args.command == "search":
        response = _request(
            args.base_url,
            "/search",
            {
                "exchange_segment": args.exchange_segment,
                "symbol": args.symbol,
            },
        )
    elif args.command in {"subscribe", "unsubscribe"}:
        response = _request(
            args.base_url,
            f"/{args.command}",
            {
                "exchange_segment": args.exchange_segment,
                "instrument_token": args.instrument_token,
                "is_index": args.index,
                "is_depth": args.depth,
            },
        )
    else:
        response = _request(args.base_url, "/shutdown", {})
    print(json.dumps(response, indent=2))


def _request(base_url: str, path: str, payload: dict | None = None):
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = Request(
        base_url.rstrip("/") + path,
        data=body,
        headers={"Content-Type": "application/json"} if body is not None else {},
        method="POST" if body is not None else "GET",
    )
    try:
        with urlopen(request, timeout=15) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        body = exc.read().decode("utf-8")
        try:
            payload = json.loads(body)
        except json.JSONDecodeError:
            payload = {"error": body or str(exc)}
        raise SystemExit(json.dumps(payload, indent=2)) from exc


def _run_paper_once(args: argparse.Namespace) -> dict:
    from trading_ai.config import (
        AppConfig,
        JournalConfig,
        MarketDataConfig,
        MarketDataProviderName,
        PositionConfig,
    )
    from trading_ai.indian_paper_runner import IndianContinuousConfig, IndianContinuousPaperRunner
    from trading_ai.reporting import build_react_dashboard_data, write_react_dashboard_data
    from trading_ai.watchlist import parse_watchlist

    service_url = args.kotak_session_service_url or args.base_url
    readiness = _request(
        service_url,
        "/readiness?require_banknifty_chain=true",
    )
    if not readiness.get("ready"):
        return {
            "status": "BLOCKED",
            "message": "Kotak live paper run was not started because readiness failed.",
            "readiness": readiness,
        }

    reports = []
    runner = IndianContinuousPaperRunner(
        AppConfig(
            market_data=MarketDataConfig(
                provider=MarketDataProviderName.KOTAK,
                kotak_session_service_url=service_url,
                indian_replay_store_file=args.indian_replay_store_file,
                indian_candle_store_file=args.indian_candle_store_file,
                indian_depth_store_file=args.indian_depth_store_file,
                indian_breadth_history_file=args.indian_breadth_history_file,
                indian_feature_history_file=args.indian_feature_history_file,
                indian_candle_feature_history_file=args.indian_candle_feature_history_file,
                indian_advisory_history_file=args.indian_advisory_history_file,
            ),
            journal=JournalConfig(enabled=True, file_path=args.journal_file),
            positions=PositionConfig(enabled=True, file_path=args.positions_file),
        ),
        IndianContinuousConfig(
            symbols=tuple(parse_watchlist(args.watchlist)),
            interval_seconds=args.interval_seconds,
            iterations=1,
            stop_loss=args.stop_loss,
            target=args.target,
            apply_exits=True,
            max_open_positions=args.max_open_positions,
            max_positions_per_symbol=args.max_positions_per_symbol,
            max_open_risk=args.max_open_risk,
            strategy_mode="unified",
        ),
    )

    def report_iteration(report) -> None:
        reports.append(json.loads(report.to_json()))
        if args.refresh_react_dashboard:
            dashboard_data = build_react_dashboard_data(
                journal_file=args.journal_file,
                positions_file=args.positions_file,
                stop_loss=args.stop_loss,
                target=args.target,
                session_risk_gate=True,
                max_open_positions=args.max_open_positions,
                max_positions_per_symbol=args.max_positions_per_symbol,
                max_open_risk=args.max_open_risk,
                provider=MarketDataProviderName.KOTAK,
                agent_performance_file=args.agent_performance_file,
                brain_outputs=runner.pipeline._last_brain_outputs,
                brain_config=runner.pipeline.unified_brain.get_config(),
                brain_weights=runner.pipeline.unified_brain.get_weights(),
                backtest={
                    "label": "Live unified paper decision",
                    "contributions": runner.pipeline._last_brain_collaboration.get(
                        "contributions", {}
                    ),
                },
                strategy_profile_scores=runner.pipeline._last_strategy_profile_score_by_symbol,
            )
            dashboard_data["collaboration"] = runner.pipeline._last_brain_collaboration
            write_react_dashboard_data(dashboard_data, args.react_dashboard_data)

    runner.run(on_report=report_iteration)
    return {
        "status": "COMPLETED",
        "mode": "live_paper",
        "order_placement": "disabled",
        "readiness": readiness,
        "reports": reports,
    }


if __name__ == "__main__":
    main()
