from __future__ import annotations

from datetime import datetime, timedelta
import json
from pathlib import Path

from trading_ai.crypto_candle_capture import JsonlCryptoCandleStore
from trading_ai.data_engine.indian_market_data import OhlcCandle
from trading_ai.eod_training_dataset import build_eod_training_dataset


def test_builds_chronological_leakage_safe_partitions(tmp_path: Path) -> None:
    start = datetime(2026, 1, 1)
    candles = [
        OhlcCandle(
            symbol="ABC",
            interval_start=start + timedelta(days=index),
            interval_seconds=86_400,
            open=100 + index,
            high=102 + index,
            low=99 + index,
            close=101 + index,
            volume_delta=1000 + index,
            oi=0,
            vwap=100.5 + index,
        )
        for index in range(20)
    ]
    candle_file = tmp_path / "candles.jsonl"
    JsonlCryptoCandleStore(str(candle_file)).replace(candles)
    output = tmp_path / "dataset.jsonl"
    manifest = tmp_path / "manifest.json"

    report = build_eod_training_dataset(
        equity_candle_file=str(candle_file),
        option_chain_file=str(tmp_path / "missing_chains.jsonl"),
        output_file=str(output),
        manifest_file=str(manifest),
        label_horizon_sessions=2,
    )

    rows = [json.loads(line) for line in output.read_text(encoding="utf-8").splitlines()]
    assert report.labeled_rows == 17
    assert report.warmup_rows == 1
    assert report.pending_rows == 2
    assert {row["partition"] for row in rows} == {"train", "validation", "test"}
    assert rows[0]["observation_date"] == "2026-01-02"
    assert rows[0]["future_direction"] == "up"
    assert rows[0]["future_return_pct"] > 0
    assert json.loads(manifest.read_text(encoding="utf-8"))["source_files"]["equity_candles"]["sha256"]
