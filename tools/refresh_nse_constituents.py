from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trading_ai.nse_constituent_refresh import refresh_constituent_universe  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Refresh official Nifty constituent universe.")
    parser.add_argument("--index-symbol", choices=["BANKNIFTY", "NIFTY"], default="BANKNIFTY")
    parser.add_argument("--output-file", default="data/nse_constituents.json")
    args = parser.parse_args()
    print(
        json.dumps(
            refresh_constituent_universe(
                index_symbol=args.index_symbol,
                output_file=args.output_file,
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
