from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trading_ai.data_engine.breadth import (  # noqa: E402
    JsonConstituentUniverseStore,
    JsonlMarketBreadthStore,
    KotakConstituentBreadthCollector,
)


class KotakSessionHttpClient:
    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")

    def subscribe(self, exchange_segment: str, instrument_token: str) -> None:
        self._request(
            "/subscribe",
            {
                "exchange_segment": exchange_segment,
                "instrument_token": instrument_token,
                "is_index": False,
                "is_depth": False,
            },
        )

    def resolve(self, exchange_segment: str, symbol: str) -> str:
        expected_trading_symbol = f"{symbol.upper()}-EQ"
        for quote_key, cached_quote in self.quotes().items():
            data = cached_quote.get("data") if isinstance(cached_quote, dict) else None
            if (
                quote_key.startswith(f"{exchange_segment}:")
                and isinstance(data, dict)
                and str(data.get("ts") or "").upper() == expected_trading_symbol
            ):
                return quote_key.split(":", 1)[1]
        rows = self._request(
            "/search",
            {"exchange_segment": exchange_segment, "symbol": symbol},
        )
        if not isinstance(rows, list):
            raise ValueError(f"Kotak search returned no list for {symbol}.")
        equity = [
            row
            for row in rows
            if str(row.get("pTrdSymbol") or "").upper() == expected_trading_symbol
        ]
        exact = [
            row
            for row in rows
            if str(row.get("pTrdSymbol") or "").upper() == symbol.upper()
        ]
        candidates = equity or exact or rows
        if not candidates or not candidates[0].get("pSymbol"):
            raise ValueError(f"No Kotak instrument token found for {symbol}.")
        return str(candidates[0]["pSymbol"])

    def quotes(self) -> dict:
        return self._request("/quotes")

    def _request(self, path: str, payload: dict | None = None):
        body = json.dumps(payload).encode("utf-8") if payload is not None else None
        request = Request(self.base_url + path, data=body, method="POST" if body else "GET")
        request.add_header("Content-Type", "application/json")
        with urlopen(request, timeout=30) as response:
            return json.loads(response.read().decode("utf-8"))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Capture Kotak constituent breadth without placing orders.")
    parser.add_argument("--base-url", default="http://127.0.0.1:8765")
    parser.add_argument("--index-symbol", default="BANKNIFTY")
    parser.add_argument("--constituent-file", default="data/nse_constituents.json")
    parser.add_argument("--output-file", default="data/nse_breadth_history.jsonl")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    constituents = JsonConstituentUniverseStore(args.constituent_file).read_all()
    collector = KotakConstituentBreadthCollector(
        session_client=KotakSessionHttpClient(args.base_url)
    )
    snapshot = collector.capture(index_symbol=args.index_symbol, constituents=constituents)
    if snapshot is None:
        print(json.dumps({"status": "NO_DATA", "constituents": len(constituents)}, indent=2))
        return
    JsonlMarketBreadthStore(args.output_file).append(snapshot)
    print(
        json.dumps(
            {
                "status": "CAPTURED",
                "missing_symbols": collector.last_missing_symbols,
                "breadth": snapshot.to_dict(),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
