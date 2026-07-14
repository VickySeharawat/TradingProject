from __future__ import annotations

import json
from pathlib import Path
import time
from typing import Any
from urllib.request import Request, urlopen

from trading_ai.data_engine.breadth import JsonConstituentUniverseStore


class KotakCashUniverseClient:
    def __init__(self, base_url: str = "http://127.0.0.1:8765") -> None:
        self.base_url = base_url.rstrip("/")
        self._quote_cache: dict | None = None

    def resolve_eq(self, symbol: str) -> str:
        expected = f"{symbol.upper()}-EQ"
        for key, quote in self.quotes().items():
            data = quote.get("data") if isinstance(quote, dict) else None
            if isinstance(data, dict) and str(data.get("ts") or "").upper() == expected:
                return key
        rows = self._request(
            "/search",
            {"exchange_segment": "nse_cm", "symbol": symbol},
        )
        matches = [
            row
            for row in rows
            if str(row.get("pTrdSymbol") or "").upper() == expected
        ]
        if not matches:
            raise ValueError(f"No NSE EQ instrument found for {symbol}.")
        return f"nse_cm:{matches[0]['pSymbol']}"

    def subscribe(self, instrument_key: str) -> None:
        exchange_segment, instrument_token = instrument_key.split(":", 1)
        self._request(
            "/subscribe",
            {
                "exchange_segment": exchange_segment,
                "instrument_token": instrument_token,
                "is_index": False,
                "is_depth": False,
            },
        )

    def quotes(self) -> dict:
        if self._quote_cache is None:
            self._quote_cache = self._request("/quotes")
        return self._quote_cache

    def refresh_quotes(self) -> dict:
        self._quote_cache = self._request("/quotes")
        return self._quote_cache

    def _request(self, path: str, payload: dict | None = None) -> Any:
        body = json.dumps(payload).encode("utf-8") if payload is not None else None
        request = Request(
            self.base_url + path,
            data=body,
            method="POST" if body else "GET",
            headers={"Content-Type": "application/json"},
        )
        with urlopen(request, timeout=30) as response:
            return json.loads(response.read().decode("utf-8"))


def build_nifty50_under_price_universe(
    constituent_file: str,
    *,
    max_price: float = 1000.0,
    client: KotakCashUniverseClient | None = None,
    warmup_seconds: float = 2.0,
) -> dict[str, str]:
    session = client or KotakCashUniverseClient()
    definitions = JsonConstituentUniverseStore(constituent_file).read_all()
    instrument_map = {}
    for definition in definitions:
        key = session.resolve_eq(definition.symbol)
        session.subscribe(key)
        instrument_map[definition.symbol] = key

    if warmup_seconds > 0:
        time.sleep(warmup_seconds)
    quotes = session.refresh_quotes()
    return {
        symbol: key
        for symbol, key in instrument_map.items()
        if 0 < _ltp(quotes.get(key)) < max_price
    }


def universe_file_exists(path: str) -> bool:
    return Path(path).is_file()


def _ltp(quote: dict | None) -> float:
    data = (quote or {}).get("data")
    if not isinstance(data, dict):
        return 0.0
    try:
        return float(data.get("ltp") or data.get("last_price") or 0)
    except (TypeError, ValueError):
        return 0.0
