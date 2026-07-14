from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import json
from pathlib import Path
import time

from trading_ai.crypto_intelligence_capture import JsonlCryptoIntelligenceStore
from trading_ai.data_engine.indian_market_data import JsonlOhlcCandleStore, OhlcCandle


@dataclass(frozen=True)
class CryptoCandleCaptureReport:
    observations: int
    candles: int
    candle_file: str


class JsonlCryptoCandleStore(JsonlOhlcCandleStore):
    def replace(self, candles: list[OhlcCandle]) -> None:
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = self.file_path.with_suffix(self.file_path.suffix + ".tmp")
        with temp_path.open("w", encoding="utf-8") as candle_file:
            for candle in candles:
                candle_file.write(json.dumps(candle.to_dict(), sort_keys=True) + "\n")
        for attempt in range(5):
            try:
                temp_path.replace(self.file_path)
                return
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(0.1)


def capture_crypto_candles(
    *,
    observation_file: str,
    candle_file: str,
    interval_seconds: int = 60,
) -> CryptoCandleCaptureReport:
    observations = JsonlCryptoIntelligenceStore(observation_file).read_all()
    captured = build_crypto_mark_candles(
        observations,
        interval_seconds=interval_seconds,
    )
    store = JsonlCryptoCandleStore(candle_file)
    merged = {
        (candle.symbol, candle.interval_start, candle.interval_seconds): candle
        for candle in store.read_all()
    }
    # Live observation-derived candles replace the same completed bucket, while
    # older historical OHLCV rows remain intact. Rebuilding the live capture
    # must never truncate a separately downloaded backfill.
    merged.update({
        (candle.symbol, candle.interval_start, candle.interval_seconds): candle
        for candle in captured
    })
    candles = sorted(
        merged.values(),
        key=lambda candle: (candle.symbol, candle.interval_start, candle.interval_seconds),
    )
    store.replace(candles)
    return CryptoCandleCaptureReport(
        observations=len(observations),
        candles=len(candles),
        candle_file=candle_file,
    )


def build_crypto_mark_candles(
    observations: list[dict],
    *,
    interval_seconds: int = 60,
) -> list[OhlcCandle]:
    if interval_seconds <= 0:
        raise ValueError("Candle interval must be greater than zero.")
    grouped: dict[tuple[str, datetime], list[tuple[datetime, float, int]]] = {}
    latest_bucket: dict[str, datetime] = {}
    for row in observations:
        mark_price = row.get("features", {}).get("mark_price")
        if mark_price is None:
            continue
        symbol = str(row["symbol"])
        captured_at = datetime.fromisoformat(str(row["captured_at"]))
        bucket = _interval_start(captured_at, interval_seconds)
        grouped.setdefault((symbol, bucket), []).append(
            (captured_at, float(mark_price), int(row.get("features", {}).get("oi") or 0))
        )
        latest_bucket[symbol] = max(latest_bucket.get(symbol, bucket), bucket)

    candles = []
    for (symbol, bucket), ticks in sorted(grouped.items()):
        if bucket == latest_bucket[symbol]:
            continue
        ticks.sort(key=lambda item: item[0])
        prices = [item[1] for item in ticks]
        candles.append(
            OhlcCandle(
                symbol=symbol,
                interval_start=bucket,
                interval_seconds=interval_seconds,
                open=prices[0],
                high=max(prices),
                low=min(prices),
                close=prices[-1],
                volume_delta=0,
                oi=ticks[-1][2],
                vwap=sum(prices) / len(prices),
                tick_count=len(prices),
            )
        )
    return candles


def _interval_start(timestamp: datetime, interval_seconds: int) -> datetime:
    epoch = int(timestamp.timestamp())
    return datetime.fromtimestamp(epoch - epoch % interval_seconds)
