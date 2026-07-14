from __future__ import annotations

import argparse
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trading_ai.execution_engine.journal import TradeJournal
from trading_ai.execution_engine.report import summarize_journal


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Summarize paper trading journal results.")
    parser.add_argument("--journal-file", default="data/trade_journal.jsonl")
    parser.add_argument("--format", choices=["text", "json"], default="text")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    rows = TradeJournal(args.journal_file).read_all()
    summary = summarize_journal(rows)
    if args.format == "json":
        print(summary.to_json())
    else:
        print(summary.to_text())


if __name__ == "__main__":
    main()
