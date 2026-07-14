from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

from trading_ai.data_engine.indian_market_data import JsonlOhlcCandleStore
from trading_ai.nse_official_index_refresh import refresh_latest_nse_official_indices


def _fetch(url: str) -> dict:
    query = parse_qs(urlparse(url).query)
    day = query["from"][0]
    if day == "08-06-2026":
        return {"data": []}
    if "vixhistory" in url:
        return {
            "data": [{
                "EOD_TIMESTAMP": "05-JUN-2026",
                "EOD_OPEN_INDEX_VAL": 15.885,
                "EOD_HIGH_INDEX_VAL": 16.37,
                "EOD_LOW_INDEX_VAL": 13.46,
                "EOD_CLOSE_INDEX_VAL": 15.79,
            }]
        }
    name = query["indexType"][0]
    values = (
        (23478.95, 23516.35, 23282.65, 23366.7, 366208223, 28432.83)
        if name == "NIFTY 50"
        else (54405.2, 54865.5, 54140.6, 54496.25, 368963233, 9300.99)
    )
    return {
        "data": [{
            "EOD_TIMESTAMP": "05-JUN-2026",
            "EOD_OPEN_INDEX_VAL": values[0],
            "EOD_HIGH_INDEX_VAL": values[1],
            "EOD_LOW_INDEX_VAL": values[2],
            "EOD_CLOSE_INDEX_VAL": values[3],
            "HIT_TRADED_QTY": values[4],
            "HIT_TURN_OVER": values[5],
        }]
    }


def test_refreshes_and_idempotently_hydrates_official_indices(tmp_path: Path) -> None:
    kwargs = {
        "raw_root": str(tmp_path / "raw"),
        "manifest_file": str(tmp_path / "manifest.json"),
        "normalized_file": str(tmp_path / "indices.jsonl"),
        "candle_file": str(tmp_path / "candles.jsonl"),
        "holiday_file": str(tmp_path / "holidays.json"),
        "now": datetime(2026, 6, 7, 10, tzinfo=ZoneInfo("Asia/Kolkata")),
        "fetch_json": _fetch,
    }
    first = refresh_latest_nse_official_indices(**kwargs)
    kwargs["fetch_json"] = lambda url: (_ for _ in ()).throw(
        AssertionError("cache reuse must not call NSE")
    )
    second = refresh_latest_nse_official_indices(**kwargs)

    assert first.market_date == "2026-06-05"
    assert first.index_rows_imported == 3
    assert first.candles_imported == 2
    assert second.index_rows_existing == 3
    assert second.candles_existing == 2
    assert {row.symbol for row in JsonlOhlcCandleStore(kwargs["candle_file"]).read_all()} == {
        "NIFTY",
        "BANKNIFTY",
    }
    assert len(json.loads(Path(kwargs["manifest_file"]).read_text(encoding="utf-8"))) == 3


def test_looks_back_until_all_three_datasets_are_available(tmp_path: Path) -> None:
    report = refresh_latest_nse_official_indices(
        raw_root=str(tmp_path / "raw"),
        manifest_file=str(tmp_path / "manifest.json"),
        normalized_file=str(tmp_path / "indices.jsonl"),
        candle_file=str(tmp_path / "candles.jsonl"),
        holiday_file=str(tmp_path / "holidays.json"),
        now=datetime(2026, 6, 8, 20, tzinfo=ZoneInfo("Asia/Kolkata")),
        fetch_json=_fetch,
    )

    assert report.market_date == "2026-06-05"
