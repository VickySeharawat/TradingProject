from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trading_ai.crypto_real_decision_report import (  # noqa: E402
    run_crypto_real_decision_validation,
    write_crypto_real_decision_validation_report,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Validate real crypto journal decisions against replayed indicators and brains."
    )
    parser.add_argument("--journal-file", default="data/delta_trade_journal.jsonl")
    parser.add_argument("--candle-file", default="data/delta_crypto_mark_candles.jsonl")
    parser.add_argument("--intelligence-file", default="data/delta_intelligence_observations.jsonl")
    parser.add_argument("--profile-file", default="data/strategy_profiles.json")
    parser.add_argument("--builder-file", default=None)
    parser.add_argument("--brain-config-file", default="data/brain_config.json")
    parser.add_argument("--symbols", default="BTCUSD,ETHUSD")
    parser.add_argument("--limit", type=int, default=6)
    parser.add_argument("--report-json", default="reports/crypto_real_decision_validation.json")
    parser.add_argument("--report-md", default="reports/crypto_real_decision_validation.md")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    report = run_crypto_real_decision_validation(
        journal_file=args.journal_file,
        candle_file=args.candle_file,
        intelligence_file=args.intelligence_file,
        profile_file=args.profile_file,
        builder_file=args.builder_file,
        brain_config_file=args.brain_config_file,
        symbols=tuple(symbol.strip().upper() for symbol in args.symbols.split(",") if symbol.strip()),
        limit=args.limit,
    )
    write_crypto_real_decision_validation_report(
        report,
        json_file=args.report_json,
        markdown_file=args.report_md,
    )
    print(json.dumps({
        "status": report["summary"]["status"],
        "decisions_checked": report["summary"]["decisions_checked"],
        "report_json": args.report_json,
        "report_md": args.report_md,
    }, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
