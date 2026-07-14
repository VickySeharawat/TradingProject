from __future__ import annotations

import json
from pathlib import Path

from trading_ai.crypto_historical_candles import download_crypto_historical_candles
from trading_ai.data_engine.indian_market_data import JsonlOhlcCandleStore


def test_downloads_chunks_and_deduplicates(tmp_path: Path) -> None:
    candle_file = tmp_path / "candles.jsonl"
    manifest_file = tmp_path / "manifest.json"
    urls = []

    def fetch(url: str) -> dict:
        urls.append(url)
        return {
            "result": [
                {
                    "time": 1_700_000_000,
                    "open": "100",
                    "high": "110",
                    "low": "90",
                    "close": "105",
                    "volume": "12.9",
                }
            ]
        }

    report = download_crypto_historical_candles(
        symbols=("BTCUSD",),
        start=1_700_000_000,
        end=1_700_007_200,
        candle_file=str(candle_file),
        raw_dir=str(tmp_path / "raw"),
        manifest_file=str(manifest_file),
        chunk_seconds=3_600,
        fetch_json=fetch,
    )

    assert len(urls) == 2
    assert report.requested_chunks == 2
    assert report.downloaded_rows == 2
    assert report.imported == 1
    assert report.duplicates == 1
    candle = JsonlOhlcCandleStore(str(candle_file)).read_all()[0]
    assert candle.symbol == "BTCUSD"
    assert candle.volume_delta == 12
    assert candle.vwap == 105
    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    assert manifest["normalization"]["vwap"].endswith("close-price fallback")
    assert len(list((tmp_path / "raw").glob("*.json"))) == 2

    second = download_crypto_historical_candles(
        symbols=("BTCUSD",),
        start=1_700_000_000,
        end=1_700_007_200,
        candle_file=str(candle_file),
        raw_dir=str(tmp_path / "raw"),
        manifest_file=str(manifest_file),
        chunk_seconds=3_600,
        fetch_json=lambda _: (_ for _ in ()).throw(AssertionError("unexpected fetch")),
    )
    assert second.imported == 0
    assert second.duplicates == 2


def test_rejects_invalid_ohlc(tmp_path: Path) -> None:
    report = download_crypto_historical_candles(
        symbols=("ETHUSD",),
        start=1,
        end=2,
        candle_file=str(tmp_path / "candles.jsonl"),
        raw_dir=str(tmp_path / "raw"),
        manifest_file=str(tmp_path / "manifest.json"),
        fetch_json=lambda _: {
            "result": [
                {
                    "time": 1,
                    "open": 100,
                    "high": 90,
                    "low": 80,
                    "close": 95,
                    "volume": 1,
                }
            ]
        },
    )

    assert report.rejected == 1
    assert report.imported == 0
