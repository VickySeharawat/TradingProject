from datetime import datetime, timedelta
from pathlib import Path

from trading_ai.crypto_candle_capture import (
    JsonlCryptoCandleStore,
    build_crypto_mark_candles,
    capture_crypto_candles,
)
from trading_ai.crypto_intelligence_capture import JsonlCryptoIntelligenceStore


def _observation(timestamp: datetime, price: float, oi: int = 1000) -> dict:
    return {
        "symbol": "BTCUSD",
        "captured_at": timestamp.isoformat(),
        "features": {"mark_price": price, "oi": oi},
        "advisory_signals": [],
    }


def test_crypto_candles_build_only_completed_bucket():
    start = datetime(2026, 6, 2, 10, 0)
    candles = build_crypto_mark_candles(
        [
            _observation(start, 100),
            _observation(start + timedelta(seconds=20), 103),
            _observation(start + timedelta(seconds=40), 99),
            _observation(start + timedelta(minutes=1), 101),
        ]
    )

    assert len(candles) == 1
    assert (candles[0].open, candles[0].high, candles[0].low, candles[0].close) == (
        100,
        103,
        99,
        99,
    )
    assert candles[0].tick_count == 3


def test_crypto_candle_capture_rebuild_is_idempotent(tmp_path):
    observation_file = tmp_path / "observations.jsonl"
    candle_file = tmp_path / "candles.jsonl"
    start = datetime(2026, 6, 2, 10, 0)
    JsonlCryptoIntelligenceStore(str(observation_file)).append_new(
        [_observation(start, 100), _observation(start + timedelta(minutes=1), 101)]
    )

    capture_crypto_candles(
        observation_file=str(observation_file),
        candle_file=str(candle_file),
    )
    capture_crypto_candles(
        observation_file=str(observation_file),
        candle_file=str(candle_file),
    )

    assert len(JsonlCryptoCandleStore(str(candle_file)).read_all()) == 1


def test_crypto_candle_capture_preserves_historical_rows(tmp_path):
    observation_file = tmp_path / "observations.jsonl"
    candle_file = tmp_path / "candles.jsonl"
    historical_start = datetime(2026, 1, 1, 10, 0)
    live_start = datetime(2026, 6, 2, 10, 0)
    store = JsonlCryptoCandleStore(str(candle_file))
    historical = build_crypto_mark_candles([
        _observation(historical_start, 90),
        _observation(historical_start + timedelta(minutes=1), 91),
    ])[0]
    store.replace([historical])
    JsonlCryptoIntelligenceStore(str(observation_file)).append_new([
        _observation(live_start, 100),
        _observation(live_start + timedelta(minutes=1), 101),
    ])

    report = capture_crypto_candles(
        observation_file=str(observation_file),
        candle_file=str(candle_file),
    )

    rows = store.read_all()
    assert report.candles == 2
    assert [row.interval_start for row in rows] == [historical_start, live_start]


def test_crypto_candle_store_retries_windows_replace(monkeypatch, tmp_path):
    store = JsonlCryptoCandleStore(str(tmp_path / "candles.jsonl"))
    original_replace = Path.replace
    attempts = {"count": 0}

    def flaky_replace(path, target):
        attempts["count"] += 1
        if attempts["count"] == 1:
            raise PermissionError("temporary Windows lock")
        return original_replace(path, target)

    monkeypatch.setattr(Path, "replace", flaky_replace)
    store.replace([])

    assert attempts["count"] == 2
