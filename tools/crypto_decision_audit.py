from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trading_ai.crypto_decision_audit import (  # noqa: E402
    run_crypto_decision_audit,
    write_crypto_decision_audit_report,
)
from trading_ai.strategy_profile import StrategyProfileStore  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Audit crypto VWAP, strategy profile, brain output, and paper-signal rejection reasons."
    )
    parser.add_argument("--symbol", choices=["BTCUSD", "ETHUSD"], default="BTCUSD")
    parser.add_argument("--candle-file", default="data/delta_crypto_mark_candles.jsonl")
    parser.add_argument("--intelligence-file", default="data/delta_intelligence_observations.jsonl")
    parser.add_argument("--profile-file", default="data/strategy_profiles.json")
    parser.add_argument("--builder-file", default=None)
    parser.add_argument("--brain-config-file", default="data/brain_config.json")
    parser.add_argument("--as-of", default=None, help="ISO timestamp; latest candle is used when omitted.")
    parser.add_argument("--reference-vwap", type=float, default=None)
    parser.add_argument("--reference-source", default="manual")
    parser.add_argument(
        "--no-prompt",
        action="store_true",
        help="Do not ask for a reference VWAP when --reference-vwap is omitted.",
    )
    parser.add_argument("--tolerance-pct", type=float, default=0.05)
    parser.add_argument("--report-json", default="reports/crypto_decision_audit.json")
    parser.add_argument("--report-md", default="reports/crypto_decision_audit.md")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    reference_vwap = args.reference_vwap
    reference_source = args.reference_source
    reference_values = {}
    active_vwap_rules = _active_vwap_rules(args.profile_file)
    if reference_vwap is not None:
        key = (
            f"{active_vwap_rules[0].timeframe}:vwap"
            if active_vwap_rules
            else "1m:vwap"
        )
        reference_values[key] = reference_vwap
    if reference_vwap is None and not args.no_prompt:
        if not active_vwap_rules:
            print("Active crypto Strategy Profile has no enabled VWAP rule; skipping VWAP reference prompt.")
        for rule in active_vwap_rules:
            key = f"{rule.timeframe}:vwap"
            value = input(
                "Enter trusted/reference {timeframe} VWAP for active rule {rule_id}, "
                "or press Enter to skip: ".format(
                    timeframe=rule.timeframe,
                    rule_id=rule.id,
                )
            ).strip()
            if not value:
                continue
            try:
                reference_values[key] = float(value)
            except ValueError:
                raise SystemExit(f"Invalid VWAP value for {key}: {value!r}") from None
        if reference_values:
            source = input("Reference source label [manual]: ").strip()
            reference_source = source or reference_source
    report = run_crypto_decision_audit(
        symbol=args.symbol,
        candle_file=args.candle_file,
        intelligence_file=args.intelligence_file,
        profile_file=args.profile_file,
        builder_file=args.builder_file,
        brain_config_file=args.brain_config_file,
        as_of=args.as_of,
        reference_vwap=reference_vwap,
        reference_values=reference_values,
        reference_source=reference_source,
        tolerance_pct=args.tolerance_pct,
    )
    write_crypto_decision_audit_report(
        report,
        json_file=args.report_json,
        markdown_file=args.report_md,
    )
    print(json.dumps(_terminal_summary(report, args), indent=2, sort_keys=True))


def _active_vwap_rules(profile_file: str):
    profile = StrategyProfileStore(profile_file).active_profile("crypto")
    return [
        rule
        for rule in profile.trend_rules
        if rule.enabled and rule.indicator == "vwap"
    ]


def _terminal_summary(report: dict, args: argparse.Namespace) -> dict:
    vwap = report["vwap_check"]
    profile_score = report["strategy_profile"]["score"]
    trade_rejected = report["paper_signal"]["rejected_reasons"]
    return {
        "symbol": report["symbol"],
        "selected_candle": report["data_window"]["selected_candle"],
        "audit_status": report["audit_validation"]["status"],
        "paper_signal": report["paper_signal"]["would_create_order"],
        "vwap_comparison": {
            "rule": vwap["rule_id"],
            "timeframe": vwap["timeframe"],
            "status": vwap["status"],
            "agent_vwap": vwap["agent_vwap"],
            "reference_vwap": vwap["reference_vwap"],
            "difference_pct": vwap["difference_pct"],
            "tolerance_pct": vwap["tolerance_pct"],
            "agent_close": vwap["agent_close"],
            "agent_price_vs_vwap_pct": vwap["agent_price_vs_vwap_pct"],
            "agent_direction": _vwap_direction(vwap),
        },
        "strategy_profile": {
            "name": report["strategy_profile"]["name"],
            "trend_score": profile_score["score"],
            "direction": profile_score["direction"],
            "passed": profile_score["passed"],
            "brain_confirmation_required": profile_score.get(
                "brain_confirmation_required",
                True,
            ),
            "reasons": profile_score["reasons"],
        },
        "audit_validation_failures": [
            item["reason"]
            for item in report["audit_validation"]["failed_reference_checks"]
        ],
        "trade_rejected_reasons": trade_rejected
        or ["No trade-gate rejection. Paper signal can still be true even when audit validation fails."],
        "findings": report["findings"],
        "report_json": args.report_json,
        "report_md": args.report_md,
    }


def _vwap_direction(vwap: dict) -> str:
    value = vwap.get("agent_price_vs_vwap_pct")
    if value is None:
        return "unavailable"
    if value > 0:
        return "bullish"
    if value < 0:
        return "bearish"
    return "neutral"


if __name__ == "__main__":
    main()
