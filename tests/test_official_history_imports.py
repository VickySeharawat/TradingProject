from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path

from trading_ai.corporate_action_adjustment import adjust_equity_candles
from trading_ai.crypto_candle_capture import JsonlCryptoCandleStore
from trading_ai.data_engine.feature_engine import FeatureEngine
from trading_ai.data_engine.historical_backfill import HistoricalCandleBackfillImporter
from trading_ai.data_engine.indian_market_data import OhlcCandle
from trading_ai.models import MarketContext, MarketSnapshot
from trading_ai.official_index_history import (
    export_official_index_candle_csv,
    import_official_index_csv,
)


OFFICIAL_VIX_SAMPLE = (
    Path(__file__).parent
    / "fixtures"
    / "official"
    / "nse_india_vix_20260601_20260605.csv"
)
OFFICIAL_NIFTY_SAMPLE = (
    Path(__file__).parent / "fixtures" / "official"
    / "nse_nifty_50_20260601_20260605.csv"
)
OFFICIAL_BANKNIFTY_SAMPLE = (
    Path(__file__).parent / "fixtures" / "official"
    / "nse_nifty_bank_20260601_20260605.csv"
)


def test_imports_official_index_aliases_idempotently(tmp_path) -> None:
    source = tmp_path / "vix.csv"
    source.write_text(
        "Date,Open,High,Low,Close\n05-JUN-2026,12,14,11,13\n",
        encoding="utf-8",
    )
    output = tmp_path / "indices.jsonl"
    first = import_official_index_csv(
        source_file=str(source), symbol="INDIA VIX", output_file=str(output)
    )
    second = import_official_index_csv(
        source_file=str(source), symbol="INDIA VIX", output_file=str(output)
    )
    assert first.imported == 1
    assert second.duplicates == 1
    assert json.loads(output.read_text(encoding="utf-8"))["symbol"] == "INDIA_VIX"


def test_official_index_import_can_explicitly_replace_source_conflicts(
    tmp_path,
) -> None:
    source = tmp_path / "index.csv"
    output = tmp_path / "indices.jsonl"
    source.write_text(
        "Date,Open,High,Low,Close,Turnover (₹ Cr)\n"
        "05-JUN-2026,100,110,90,105,123.45\n",
        encoding="utf-8",
    )
    import_official_index_csv(
        source_file=str(source), symbol="NIFTY", output_file=str(output)
    )
    source.write_text(
        "Date,Open,High,Low,Close,Turnover (₹ Cr)\n"
        "05-JUN-2026,100,110,90,106,123.45\n",
        encoding="utf-8",
    )

    report = import_official_index_csv(
        source_file=str(source),
        symbol="NIFTY",
        output_file=str(output),
        replace_conflicts=True,
    )

    assert report.conflicts == 1
    assert json.loads(output.read_text(encoding="utf-8"))["close"] == 106


def test_official_nse_vix_sample_imports_and_hydrates_feature_history(tmp_path) -> None:
    normalized = tmp_path / "indices.jsonl"
    report = import_official_index_csv(
        source_file=str(OFFICIAL_VIX_SAMPLE),
        symbol="INDIA VIX",
        output_file=str(normalized),
    )
    assert report.imported == 5
    assert report.rejected == 0

    candle_csv = tmp_path / "vix_candles.csv"
    export = export_official_index_candle_csv(
        source_file=str(OFFICIAL_VIX_SAMPLE),
        symbol="INDIA VIX",
        output_file=str(candle_csv),
    )
    candle_file = tmp_path / "candles.jsonl"
    hydration = HistoricalCandleBackfillImporter().import_csv(
        source_file=str(candle_csv),
        candle_file=str(candle_file),
    )
    candles = JsonlCryptoCandleStore(str(candle_file)).read_all()
    engine = FeatureEngine()
    engine.prime([candle.to_snapshot() for candle in candles])
    features = engine.build(
        MarketContext(
            snapshot=MarketSnapshot(
                symbol="INDIA_VIX",
                timestamp=datetime(2026, 6, 8, 9, 15),
                last_price=16,
                open=16,
                high=16,
                low=16,
                close=16,
                volume=0,
                vwap=16,
            )
        )
    )

    assert export.exported == 5
    assert hydration.imported == 5
    assert features.technical_history_count == 5
    assert features.cpr_pivot == (16.37 + 13.46 + 15.79) / 3


def test_official_nifty_samples_hydrate_live_cpr_symbols(tmp_path) -> None:
    candle_file = tmp_path / "candles.jsonl"
    for source, symbol in (
        (OFFICIAL_NIFTY_SAMPLE, "NIFTY"),
        (OFFICIAL_BANKNIFTY_SAMPLE, "BANKNIFTY"),
    ):
        candle_csv = tmp_path / f"{symbol}.csv"
        export_official_index_candle_csv(
            source_file=str(source),
            symbol=symbol,
            output_file=str(candle_csv),
        )
        report = HistoricalCandleBackfillImporter().import_csv(
            source_file=str(candle_csv),
            candle_file=str(candle_file),
        )
        assert report.imported == 5

    engine = FeatureEngine()
    candles = JsonlCryptoCandleStore(str(candle_file)).read_all()
    engine.prime([candle.to_snapshot() for candle in candles])
    expected = {
        "NIFTY": (23516.35 + 23282.65 + 23366.7) / 3,
        "BANKNIFTY": (54865.5 + 54140.6 + 54496.25) / 3,
    }
    for symbol, pivot in expected.items():
        features = engine.build(
            MarketContext(
                snapshot=MarketSnapshot(
                    symbol=symbol,
                    timestamp=datetime(2026, 6, 8, 9, 15),
                    last_price=pivot,
                    open=pivot,
                    high=pivot,
                    low=pivot,
                    close=pivot,
                    volume=0,
                    vwap=pivot,
                )
            )
        )
        assert features.cpr_pivot == pivot


def test_applies_explicit_pre_event_adjustment_factor(tmp_path) -> None:
    candle_file = tmp_path / "candles.jsonl"
    JsonlCryptoCandleStore(str(candle_file)).replace(
        [
            OhlcCandle(
                symbol="ABC", interval_start=datetime(2026, 1, 1),
                interval_seconds=86400, open=100, high=110, low=90, close=105,
                volume_delta=100, oi=0, vwap=102,
            ),
            OhlcCandle(
                symbol="ABC", interval_start=datetime(2026, 1, 3),
                interval_seconds=86400, open=52, high=55, low=50, close=53,
                volume_delta=200, oi=0, vwap=52,
            ),
        ]
    )
    actions = tmp_path / "actions.csv"
    actions.write_text(
        "symbol,ex_date,action_type,adjustment_factor\nABC,2026-01-02,split,0.5\n",
        encoding="utf-8",
    )
    output = tmp_path / "adjusted.jsonl"
    report = adjust_equity_candles(
        candle_file=str(candle_file),
        action_file=str(actions),
        output_file=str(output),
    )
    rows = JsonlCryptoCandleStore(str(output)).read_all()
    assert report.adjusted_candles == 1
    assert rows[0].close == 52.5
    assert rows[0].volume_delta == 200
    assert rows[1].close == 53
