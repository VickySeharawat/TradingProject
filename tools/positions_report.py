from __future__ import annotations

import argparse
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trading_ai.execution_engine.position_report import summarize_positions
from trading_ai.execution_engine.positions import PaperPositionStore


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Summarize paper position state.")
    parser.add_argument("--positions-file", default="data/paper_positions.json")
    parser.add_argument("--format", choices=["text", "json"], default="text")
    parser.add_argument("--open-only", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    store = PaperPositionStore(args.positions_file)
    rows = store.open_positions() if args.open_only else store.read_all()
    summary = summarize_positions(rows)
    if args.format == "json":
        print(summary.to_json())
    else:
        print(summary.to_text())


if __name__ == "__main__":
    main()
