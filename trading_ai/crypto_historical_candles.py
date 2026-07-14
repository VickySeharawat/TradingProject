from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
import hashlib
import json
from pathlib import Path
from typing import Callable
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from trading_ai.crypto_candle_capture import JsonlCryptoCandleStore
from trading_ai.data_engine.indian_market_data import OhlcCandle


@dataclass(frozen=True)
class CryptoHistoricalCandleReport:
    candle_file: str
    manifest_file: str
    requested_chunks: int
    downloaded_rows: int
    imported: int
    duplicates: int
    conflicts: int
    rejected: int


def download_crypto_historical_candles(
    *,
    symbols: tuple[str, ...],
    start: int,
    end: int,
    candle_file: str,
    raw_dir: str,
    manifest_file: str,
    resolution: str = "1m",
    chunk_seconds: int = 86_400,
    fetch_json: Callable[[str], dict] | None = None,
) -> CryptoHistoricalCandleReport:
    if start >= end:
        raise ValueError("Historical candle start must be before end.")
    if chunk_seconds <= 0:
        raise ValueError("Historical candle chunk size must be greater than zero.")

    interval_seconds = _resolution_seconds(resolution)
    fetch = fetch_json or _fetch_json
    store = JsonlCryptoCandleStore(candle_file)
    existing = {_key(candle): candle for candle in store.read_all()}
    raw_path = Path(raw_dir)
    raw_path.mkdir(parents=True, exist_ok=True)
    chunks = []
    imported = duplicates = conflicts = rejected = downloaded_rows = 0

    for symbol in symbols:
        normalized_symbol = symbol.strip().upper()
        if not normalized_symbol:
            continue
        chunk_start = start
        while chunk_start < end:
            chunk_end = min(end, chunk_start + chunk_seconds)
            query = urlencode(
                {
                    "symbol": normalized_symbol,
                    "resolution": resolution,
                    "start": chunk_start,
                    "end": chunk_end,
                }
            )
            url = f"https://api.india.delta.exchange/v2/history/candles?{query}"
            raw_file = raw_path / (
                f"{normalized_symbol}_{resolution}_{chunk_start}_{chunk_end}.json"
            )
            if raw_file.exists():
                raw_bytes = raw_file.read_bytes()
                payload = json.loads(raw_bytes)
            else:
                payload = fetch(url)
                raw_bytes = json.dumps(payload, sort_keys=True).encode("utf-8")
                raw_file.write_bytes(raw_bytes)
            result = payload.get("result")
            if not isinstance(result, list):
                raise ValueError(f"Delta historical response has no result list for {symbol}.")
            chunks.append(
                {
                    "symbol": normalized_symbol,
                    "start": chunk_start,
                    "end": chunk_end,
                    "raw_file": str(raw_file),
                    "sha256": hashlib.sha256(raw_bytes).hexdigest(),
                    "rows": len(result),
                    "expected_rows": (chunk_end - chunk_start) // interval_seconds,
                    "missing_buckets": max(
                        0,
                        ((chunk_end - chunk_start) // interval_seconds) - len(result),
                    ),
                }
            )
            downloaded_rows += len(result)
            for row in result:
                try:
                    candle = _parse_candle(
                        normalized_symbol,
                        interval_seconds,
                        row,
                    )
                except (KeyError, TypeError, ValueError):
                    rejected += 1
                    continue
                key = _key(candle)
                previous = existing.get(key)
                if previous is None:
                    existing[key] = candle
                    imported += 1
                elif asdict(previous) == asdict(candle):
                    duplicates += 1
                else:
                    conflicts += 1
            chunk_start = chunk_end

    store.replace(sorted(existing.values(), key=lambda row: (row.symbol, row.interval_start)))
    manifest = {
        "source": "Delta Exchange India v2 history/candles",
        "retrieved_at": datetime.now().isoformat(),
        "symbols": list(symbols),
        "start": start,
        "end": end,
        "resolution": resolution,
        "schema_version": 1,
        "normalization": {
            "volume_delta": "Delta candle volume converted to integer",
            "oi": "unavailable_in_candle_response; stored as 0",
            "vwap": "unavailable_in_candle_response; close-price fallback",
        },
        "chunks": chunks,
    }
    manifest_path = Path(manifest_file)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8")
    return CryptoHistoricalCandleReport(
        candle_file=candle_file,
        manifest_file=manifest_file,
        requested_chunks=len(chunks),
        downloaded_rows=downloaded_rows,
        imported=imported,
        duplicates=duplicates,
        conflicts=conflicts,
        rejected=rejected,
    )


def _parse_candle(symbol: str, interval_seconds: int, row: dict) -> OhlcCandle:
    candle = OhlcCandle(
        symbol=symbol,
        interval_start=datetime.fromtimestamp(int(row["time"])),
        interval_seconds=interval_seconds,
        open=float(row["open"]),
        high=float(row["high"]),
        low=float(row["low"]),
        close=float(row["close"]),
        volume_delta=int(float(row.get("volume") or 0)),
        oi=0,
        vwap=float(row["close"]),
        tick_count=1,
    )
    if candle.high < max(candle.open, candle.close, candle.low):
        raise ValueError("Historical candle high is inconsistent.")
    if candle.low > min(candle.open, candle.close, candle.high):
        raise ValueError("Historical candle low is inconsistent.")
    return candle


def _resolution_seconds(resolution: str) -> int:
    unit = resolution[-1:]
    value = int(resolution[:-1])
    multipliers = {"m": 60, "h": 3_600, "d": 86_400}
    if value <= 0 or unit not in multipliers:
        raise ValueError(f"Unsupported Delta candle resolution: {resolution}")
    return value * multipliers[unit]


def _key(candle: OhlcCandle) -> tuple[str, datetime, int]:
    return candle.symbol, candle.interval_start, candle.interval_seconds


def _fetch_json(url: str) -> dict:
    request = Request(url, headers={"User-Agent": "TradingAgentHistoricalBackfill/1.0"})
    with urlopen(request, timeout=10.0) as response:
        return json.loads(response.read().decode("utf-8"))
