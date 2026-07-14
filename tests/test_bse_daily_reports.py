from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
from zoneinfo import ZoneInfo

from trading_ai.bse_daily_reports import refresh_latest_bse_daily_report


SAMPLE = (
    Path(__file__).parent
    / "fixtures"
    / "official"
    / "bse_udiff_cm_20260605_sample.csv"
)


def test_refreshes_latest_bse_report_and_reuses_valid_file(tmp_path: Path) -> None:
    metadata_urls: list[str] = []
    file_urls: list[str] = []

    def fetch_json(url: str) -> dict:
        metadata_urls.append(url)
        return {
            "dsedcudiff": [
                {
                    "Filetype": "EQ",
                    "filename": "BhavCopy_BSE_CM_0_0_0_20260605_F_0000.CSV",
                }
            ]
        }

    def fetch_bytes(url: str) -> bytes:
        file_urls.append(url)
        return SAMPLE.read_bytes()

    kwargs = {
        "raw_root": str(tmp_path / "raw"),
        "manifest_file": str(tmp_path / "manifest.json"),
        "holiday_file": str(tmp_path / "holidays.json"),
        "now": datetime(2026, 6, 7, 10, tzinfo=ZoneInfo("Asia/Kolkata")),
        "fetch_json": fetch_json,
        "fetch_bytes": fetch_bytes,
    }
    first = refresh_latest_bse_daily_report(**kwargs)
    second = refresh_latest_bse_daily_report(**kwargs)

    assert first.market_date == "2026-06-05"
    assert first.downloaded == 1
    assert first.rows == 2
    assert second.existing == 1
    assert len(metadata_urls) == 2
    assert len(file_urls) == 1
    manifest = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    assert manifest[0]["rows"] == 2


def test_looks_back_when_candidate_has_no_report(tmp_path: Path) -> None:
    def fetch_json(url: str) -> dict:
        if "date=20260608" in url:
            return {"dsedcudiff": []}
        return {
            "dsedcudiff": [
                {
                    "Filetype": "EQ",
                    "filename": "BhavCopy_BSE_CM_0_0_0_20260605_F_0000.CSV",
                }
            ]
        }

    report = refresh_latest_bse_daily_report(
        raw_root=str(tmp_path / "raw"),
        manifest_file=str(tmp_path / "manifest.json"),
        holiday_file=str(tmp_path / "holidays.json"),
        now=datetime(2026, 6, 8, 20, tzinfo=ZoneInfo("Asia/Kolkata")),
        fetch_json=fetch_json,
        fetch_bytes=lambda url: SAMPLE.read_bytes(),
    )

    assert report.market_date == "2026-06-05"
