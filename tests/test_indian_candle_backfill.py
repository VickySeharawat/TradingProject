from trading_ai.data_engine.historical_backfill import HistoricalCandleBackfillImporter
from trading_ai.data_engine.feature_engine import FeatureEngine
from trading_ai.data_engine.indian_market_data import JsonlOhlcCandleStore
from trading_ai.models import MarketContext, MarketSnapshot


HEADER = "symbol,interval_start,interval_seconds,open,high,low,close,volume_delta,oi,vwap\n"


def test_historical_candle_backfill_import_is_idempotent(tmp_path):
    source = tmp_path / "candles.csv"
    source.write_text(
        HEADER
        + "banknifty,2026-06-01T09:15:00,60,100,102,99,101,10,20,100.5\n",
        encoding="utf-8",
    )
    candle_file = tmp_path / "candles.jsonl"
    importer = HistoricalCandleBackfillImporter()

    first = importer.import_csv(source_file=str(source), candle_file=str(candle_file))
    second = importer.import_csv(source_file=str(source), candle_file=str(candle_file))

    assert first.imported == 1
    assert second.duplicates == 1
    assert JsonlOhlcCandleStore(str(candle_file)).read_all()[0].symbol == "BANKNIFTY"


def test_historical_candle_backfill_preserves_conflicts_and_rejects_invalid_rows(tmp_path):
    candle_file = tmp_path / "candles.jsonl"
    initial = tmp_path / "initial.csv"
    initial.write_text(
        HEADER
        + "NIFTY,2026-06-01T09:15:00,60,100,102,99,101,10,20,100.5\n",
        encoding="utf-8",
    )
    importer = HistoricalCandleBackfillImporter()
    importer.import_csv(source_file=str(initial), candle_file=str(candle_file))
    source = tmp_path / "candles.csv"
    source.write_text(
        HEADER
        + "NIFTY,2026-06-01T09:15:00,60,100,103,99,102,10,20,100.5\n"
        + "NIFTY,2026-06-01T09:16:00,60,100,99,98,101,10,20,100.5\n",
        encoding="utf-8",
    )

    report = importer.import_csv(source_file=str(source), candle_file=str(candle_file))

    assert report.conflicts == 1
    assert report.rejected == 1
    assert len(JsonlOhlcCandleStore(str(candle_file)).read_all()) == 1


def test_imported_candles_can_prime_prior_session_cpr(tmp_path):
    source = tmp_path / "candles.csv"
    source.write_text(
        HEADER
        + "NIFTY,2026-06-01T15:29:00,60,100,110,90,105,10,20,102\n",
        encoding="utf-8",
    )
    candle_file = tmp_path / "candles.jsonl"
    HistoricalCandleBackfillImporter().import_csv(
        source_file=str(source),
        candle_file=str(candle_file),
    )
    engine = FeatureEngine()
    engine.prime(
        [
            candle.to_snapshot()
            for candle in JsonlOhlcCandleStore(str(candle_file)).read_all()
        ]
    )
    features = engine.build(
        MarketContext(
            snapshot=MarketSnapshot(
                symbol="NIFTY",
                timestamp=__import__("datetime").datetime(2026, 6, 2, 9, 15),
                last_price=106,
                open=106,
                high=106,
                low=106,
                close=106,
                volume=0,
                vwap=106,
            )
        )
    )

    assert features.cpr_pivot == 101.66666666666667
