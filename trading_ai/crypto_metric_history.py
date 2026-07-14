from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
import json
from pathlib import Path
import time
from typing import Any, Callable
from urllib.parse import urlencode
from urllib.request import Request, urlopen


@dataclass(frozen=True)
class CryptoMetricHistoryRow:
    symbol: str
    metric: str
    captured_at: str
    value: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class JsonlCryptoMetricHistoryStore:
    def __init__(self, file_path: str) -> None:
        self.file_path = Path(file_path)

    def replace(self, rows: list[CryptoMetricHistoryRow]) -> None:
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = self.file_path.with_suffix(self.file_path.suffix + ".tmp")
        with temp_path.open("w", encoding="utf-8") as history_file:
            for row in rows:
                history_file.write(json.dumps(row.to_dict(), sort_keys=True) + "\n")
        for attempt in range(5):
            try:
                temp_path.replace(self.file_path)
                return
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(0.1)

    def read_all(self) -> list[CryptoMetricHistoryRow]:
        if not self.file_path.exists():
            return []
        with self.file_path.open("r", encoding="utf-8") as history_file:
            return [
                CryptoMetricHistoryRow(**json.loads(line))
                for line in history_file
                if line.strip()
            ]


def capture_crypto_metric_history(
    *,
    symbols: tuple[str, ...],
    start: int,
    end: int,
    history_file: str,
    resolution: str = "1m",
    metrics: tuple[str, ...] = ("funding", "oi"),
    max_rows_per_request: int = 2_000,
    fetch_json: Callable[[str], dict] | None = None,
) -> list[CryptoMetricHistoryRow]:
    if start >= end:
        raise ValueError("Metric-history start must be before end.")
    if max_rows_per_request <= 0:
        raise ValueError("max_rows_per_request must be positive.")
    fetch = fetch_json or _fetch_json
    interval_seconds = _resolution_seconds(resolution)
    chunk_seconds = interval_seconds * max_rows_per_request
    store = JsonlCryptoMetricHistoryStore(history_file)
    merged = {
        (row.symbol, row.metric, row.captured_at): row
        for row in store.read_all()
    }
    tickers = {
        "funding": lambda symbol: f"FUNDING:{symbol}",
        "oi": lambda symbol: f"OI:{symbol}",
        "mark": lambda symbol: f"MARK:{symbol}",
    }
    for symbol in symbols:
        for metric in metrics:
            if metric not in tickers:
                raise ValueError(f"Unsupported Delta metric history: {metric}.")
            ticker = tickers[metric](symbol)
            chunk_start = start
            while chunk_start < end:
                chunk_end = min(end, chunk_start + chunk_seconds)
                query = urlencode(
                    {"symbol": ticker, "resolution": resolution, "start": chunk_start, "end": chunk_end}
                )
                payload = fetch(f"https://api.india.delta.exchange/v2/history/candles?{query}")
                for candle in payload.get("result", []):
                    row = CryptoMetricHistoryRow(
                        symbol=symbol,
                        metric=metric,
                        captured_at=datetime.fromtimestamp(int(candle["time"])).isoformat(),
                        value=float(candle["close"]),
                    )
                    merged[(row.symbol, row.metric, row.captured_at)] = row
                chunk_start = chunk_end
    rows = sorted(merged.values(), key=lambda row: (row.symbol, row.metric, row.captured_at))
    store.replace(rows)
    return rows


def crypto_metric_history_features(
    rows: list[CryptoMetricHistoryRow],
    symbol: str,
) -> dict[str, int | float | None]:
    result: dict[str, int | float | None] = {}
    for metric in ("funding", "oi"):
        values = [row.value for row in rows if row.symbol == symbol and row.metric == metric]
        result[f"{metric}_history_count"] = len(values)
        result[f"{metric}_percentile"] = _latest_percentile(values)
    return result


def _latest_percentile(values: list[float]) -> float | None:
    if not values:
        return None
    return round((sum(value <= values[-1] for value in values) / len(values)) * 100, 2)


def _resolution_seconds(resolution: str) -> int:
    unit = resolution[-1:]
    value = int(resolution[:-1])
    multiplier = {"m": 60, "h": 3_600, "d": 86_400}.get(unit)
    if value <= 0 or multiplier is None:
        raise ValueError(f"Unsupported metric-history resolution: {resolution}.")
    return value * multiplier


def _fetch_json(url: str) -> dict:
    request = Request(url, headers={"User-Agent": "TradingAgentPaperValidation/1.0"})
    with urlopen(request, timeout=5.0) as response:
        return json.loads(response.read().decode("utf-8"))
