from __future__ import annotations

import csv
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

from trading_ai.data_engine.indian_market_data import JsonlOhlcCandleStore, OhlcCandle


@dataclass(frozen=True)
class HistoricalCandleBackfillReport:
    source_file: str
    candle_file: str
    imported: int
    duplicates: int
    conflicts: int
    rejected: int


class HistoricalCandleBackfillImporter:
    def import_csv(self, *, source_file: str, candle_file: str) -> HistoricalCandleBackfillReport:
        source_path = Path(source_file)
        store = JsonlOhlcCandleStore(candle_file)
        existing = {
            _key(candle): candle
            for candle in store.read_all()
        }
        imported = duplicates = conflicts = rejected = 0
        with source_path.open("r", encoding="utf-8-sig", newline="") as csv_file:
            reader = csv.DictReader(csv_file)
            _require_columns(reader.fieldnames)
            for payload in reader:
                try:
                    candle = _parse_candle(payload)
                except (KeyError, TypeError, ValueError):
                    rejected += 1
                    continue
                key = _key(candle)
                previous = existing.get(key)
                if previous is None:
                    store.append(candle)
                    existing[key] = candle
                    imported += 1
                elif asdict(previous) == asdict(candle):
                    duplicates += 1
                else:
                    conflicts += 1
        return HistoricalCandleBackfillReport(
            source_file=str(source_path),
            candle_file=str(store.file_path),
            imported=imported,
            duplicates=duplicates,
            conflicts=conflicts,
            rejected=rejected,
        )


def _require_columns(fieldnames: list[str] | None) -> None:
    required = {
        "symbol",
        "interval_start",
        "interval_seconds",
        "open",
        "high",
        "low",
        "close",
        "volume_delta",
        "oi",
        "vwap",
    }
    missing = sorted(required - set(fieldnames or []))
    if missing:
        raise ValueError("Historical candle CSV is missing required columns: " + ", ".join(missing))


def _parse_candle(payload: dict[str, str]) -> OhlcCandle:
    candle = OhlcCandle(
        symbol=payload["symbol"].strip().upper(),
        interval_start=datetime.fromisoformat(payload["interval_start"]),
        interval_seconds=int(payload["interval_seconds"]),
        open=float(payload["open"]),
        high=float(payload["high"]),
        low=float(payload["low"]),
        close=float(payload["close"]),
        volume_delta=int(payload["volume_delta"]),
        oi=int(payload["oi"]),
        vwap=float(payload["vwap"]),
        tick_count=int(payload.get("tick_count") or 1),
    )
    if not candle.symbol:
        raise ValueError("Historical candle symbol is required.")
    if candle.interval_seconds <= 0:
        raise ValueError("Historical candle interval must be greater than zero.")
    if candle.high < max(candle.open, candle.close, candle.low):
        raise ValueError("Historical candle high is inconsistent.")
    if candle.low > min(candle.open, candle.close, candle.high):
        raise ValueError("Historical candle low is inconsistent.")
    return candle


def _key(candle: OhlcCandle) -> tuple[str, datetime, int]:
    return candle.symbol, candle.interval_start, candle.interval_seconds
