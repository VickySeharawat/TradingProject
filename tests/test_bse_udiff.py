from __future__ import annotations

import csv
import zipfile
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from trading_ai.bse_udiff import (
    BseUdiffError,
    export_bse_cash_candle_csv,
    load_bse_udiff,
)
from trading_ai.data_engine.historical_backfill import HistoricalCandleBackfillImporter
from trading_ai.data_engine.indian_market_data import JsonlOhlcCandleStore


OFFICIAL_SAMPLE = (
    Path(__file__).parent
    / "fixtures"
    / "official"
    / "bse_udiff_cm_20260605_sample.csv"
)


HEADERS = [
    "TradDt",
    "BizDt",
    "Sgmt",
    "Src",
    "FinInstrmTp",
    "FinInstrmId",
    "ISIN",
    "TckrSymb",
    "SctySrs",
    "OpnPric",
    "HghPric",
    "LwPric",
    "ClsPric",
    "LastPric",
    "PrvsClsgPric",
    "TtlTradgVol",
    "TtlTrfVal",
    "TtlNbOfTxsExctd",
]


def _row(**changes: str) -> dict[str, str]:
    row = {
        "TradDt": "2026-06-05",
        "BizDt": "2026-06-05",
        "Sgmt": "CM",
        "Src": "BSE",
        "FinInstrmTp": "STK",
        "FinInstrmId": "500325",
        "ISIN": "INE002A01018",
        "TckrSymb": "RELIANCE",
        "SctySrs": "A",
        "OpnPric": "1410.00",
        "HghPric": "1432.50",
        "LwPric": "1401.10",
        "ClsPric": "1428.75",
        "LastPric": "1429.00",
        "PrvsClsgPric": "1408.20",
        "TtlTradgVol": "125000",
        "TtlTrfVal": "178000000.50",
        "TtlNbOfTxsExctd": "9500",
    }
    row.update(changes)
    return row


def _write_csv(path: Path, rows: list[dict[str, str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=HEADERS)
        writer.writeheader()
        writer.writerows(rows)


def test_loads_official_udiff_types_from_csv(tmp_path: Path) -> None:
    source = tmp_path / "BhavCopy_BSE_CM_0_0_0_20260605_F_0000.csv"
    _write_csv(source, [_row()])

    rows = load_bse_udiff(source)

    assert rows[0]["TradDt"] == date(2026, 6, 5)
    assert rows[0]["ClsPric"] == Decimal("1428.75")
    assert rows[0]["TtlTradgVol"] == Decimal("125000")
    assert rows[0]["TckrSymb"] == "RELIANCE"


def test_loads_single_csv_from_official_zip(tmp_path: Path) -> None:
    csv_path = tmp_path / "bhav.csv"
    _write_csv(csv_path, [_row()])
    archive = tmp_path / "BhavCopy_BSE_CM_0_0_0_20260605_F_0000.csv.zip"
    with zipfile.ZipFile(archive, "w") as output:
        output.write(csv_path, csv_path.name)

    assert len(load_bse_udiff(archive)) == 1


def test_rejects_non_bse_source(tmp_path: Path) -> None:
    source = tmp_path / "wrong.csv"
    _write_csv(source, [_row(Src="NSE")])

    with pytest.raises(BseUdiffError, match="non-BSE source"):
        load_bse_udiff(source)


def test_rejects_duplicate_instrument_rows(tmp_path: Path) -> None:
    source = tmp_path / "duplicates.csv"
    _write_csv(source, [_row(), _row()])

    with pytest.raises(BseUdiffError, match="Duplicate instrument"):
        load_bse_udiff(source)


def test_official_bse_sample_exports_hydratable_cash_candles(
    tmp_path: Path,
) -> None:
    rows = load_bse_udiff(OFFICIAL_SAMPLE)
    candle_csv = tmp_path / "bse_candles.csv"
    exported = export_bse_cash_candle_csv(OFFICIAL_SAMPLE, candle_csv)
    candle_file = tmp_path / "candles.jsonl"
    report = HistoricalCandleBackfillImporter().import_csv(
        source_file=str(candle_csv),
        candle_file=str(candle_file),
    )
    candles = JsonlOhlcCandleStore(str(candle_file)).read_all()

    assert len(rows) == 2
    assert exported == 2
    assert report.imported == 2
    assert candles[0].symbol == "ABB"
    assert candles[0].vwap == pytest.approx(63446815 / 8853)
