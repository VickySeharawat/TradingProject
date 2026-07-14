from __future__ import annotations

import argparse
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trading_ai.kotak_session_service import serve_kotak_session


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the localhost Kotak session service.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    print(f"Kotak session service listening on http://{args.host}:{args.port}")
    serve_kotak_session(host=args.host, port=args.port)


if __name__ == "__main__":
    main()
