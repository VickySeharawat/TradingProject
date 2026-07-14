from pathlib import Path

from trading_ai.crypto_metric_history import (
    CryptoMetricHistoryRow,
    JsonlCryptoMetricHistoryStore,
    capture_crypto_metric_history,
    crypto_metric_history_features,
)
from trading_ai.delta_stream_service import DeltaStreamManager


def test_crypto_metric_history_capture_and_features(tmp_path):
    def fetch(url):
        base = 1 if "FUNDING" in url else 100
        return {
            "result": [
                {"time": 1_780_000_000, "close": base},
                {"time": 1_780_000_060, "close": base + 1},
            ]
        }

    rows = capture_crypto_metric_history(
        symbols=("BTCUSD",),
        start=1,
        end=2,
        history_file=str(tmp_path / "history.jsonl"),
        fetch_json=fetch,
    )
    features = crypto_metric_history_features(rows, "BTCUSD")

    assert len(rows) == 4
    assert features["funding_history_count"] == 2
    assert features["funding_percentile"] == 100.0
    assert features["oi_history_count"] == 2


def test_crypto_metric_history_chunks_merges_and_supports_mark(tmp_path):
    calls = []

    def fetch(url):
        calls.append(url)
        metric_value = 10 if "MARK" in url else 1
        return {"result": [{"time": 1_780_000_000 + len(calls), "close": metric_value}]}

    history_file = tmp_path / "history.jsonl"
    JsonlCryptoMetricHistoryStore(str(history_file)).replace([
        CryptoMetricHistoryRow("BTCUSD", "oi", "2026-06-01T00:00:00", 100),
    ])

    rows = capture_crypto_metric_history(
        symbols=("BTCUSD",),
        start=0,
        end=180,
        history_file=str(history_file),
        metrics=("mark",),
        max_rows_per_request=2,
        fetch_json=fetch,
    )

    assert len(calls) == 2
    assert any(row.metric == "oi" for row in rows)
    assert len([row for row in rows if row.metric == "mark"]) == 2


def test_delta_stream_exposes_crypto_metric_history(tmp_path):
    history_file = tmp_path / "history.jsonl"
    JsonlCryptoMetricHistoryStore(str(history_file)).replace(
        [
            CryptoMetricHistoryRow("BTCUSD", "funding", "2026-06-02T10:00:00", 0.1),
            CryptoMetricHistoryRow("BTCUSD", "funding", "2026-06-02T10:01:00", 0.2),
            CryptoMetricHistoryRow("BTCUSD", "oi", "2026-06-02T10:00:00", 100),
            CryptoMetricHistoryRow("BTCUSD", "oi", "2026-06-02T10:01:00", 90),
        ]
    )
    manager = DeltaStreamManager(metric_history_file=str(history_file))
    manager.quotes["BTCUSD"] = {
        "mark_price": "100",
        "spot_price": "100",
        "open": "100",
        "funding_rate": "0.2",
    }

    features = manager.crypto_intelligence()["BTCUSD"]["features"]

    assert features["funding_history_count"] == 2
    assert features["funding_percentile"] == 100.0
    assert features["oi_percentile"] == 50.0


def test_crypto_metric_history_store_retries_windows_replace(monkeypatch, tmp_path):
    store = JsonlCryptoMetricHistoryStore(str(tmp_path / "history.jsonl"))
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
