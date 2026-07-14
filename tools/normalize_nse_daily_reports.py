from __future__ import annotations

import argparse
from dataclasses import asdict
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trading_ai.nse_udiff_normalizer import normalize_nse_udiff_reports


def main() -> None:
    parser = argparse.ArgumentParser(description="Normalize downloaded NSE UDiFF reports.")
    parser.add_argument("--raw-root", default="data/history/raw/indian/nse_daily")
    parser.add_argument(
        "--equity-candle-file",
        default="data/history/normalized/nse_equity_eod_candles.jsonl",
    )
    parser.add_argument(
        "--derivative-file",
        default="data/history/normalized/nse_derivative_eod.jsonl",
    )
    parser.add_argument(
        "--option-chain-file",
        default="data/history/normalized/nse_index_option_chains.jsonl",
    )
    parser.add_argument(
        "--state-file",
        default="data/history/manifests/nse_udiff_normalization_state.json",
    )
    args = parser.parse_args()
    report = normalize_nse_udiff_reports(
        raw_root=args.raw_root,
        equity_candle_file=args.equity_candle_file,
        derivative_file=args.derivative_file,
        option_chain_file=args.option_chain_file,
        state_file=args.state_file,
    )
    print(json.dumps(asdict(report), sort_keys=True))


if __name__ == "__main__":
    main()
