from __future__ import annotations

from datetime import datetime
from io import BytesIO
import json
from pathlib import Path
from zoneinfo import ZoneInfo
from zipfile import ZIP_DEFLATED, ZipFile
from urllib.error import HTTPError

from trading_ai.nse_daily_reports import (
    refresh_latest_nse_daily_reports,
    refresh_nse_daily_report_history,
)


def _zip_payload(name: str) -> bytes:
    output = BytesIO()
    with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr(name, "TradDt,BizDt\n2026-06-05,2026-06-05\n")
    return output.getvalue()


def test_refreshes_previous_session_on_weekend_and_is_idempotent(tmp_path: Path) -> None:
    urls = []

    def fetch(url: str) -> bytes:
        urls.append(url)
        return _zip_payload(Path(url).stem)

    kwargs = {
        "raw_root": str(tmp_path / "raw"),
        "manifest_file": str(tmp_path / "manifest.json"),
        "holiday_file": str(tmp_path / "holidays.json"),
        "now": datetime(2026, 6, 7, 10, tzinfo=ZoneInfo("Asia/Kolkata")),
        "fetch_bytes": fetch,
    }
    first = refresh_latest_nse_daily_reports(**kwargs)
    second = refresh_latest_nse_daily_reports(**kwargs)

    assert first.market_date == "2026-06-05"
    assert first.downloaded == 2
    assert second.downloaded == 0
    assert second.existing == 2
    assert len(urls) == 2
    assert len(json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))) == 2


def test_uses_previous_day_before_reports_are_ready(tmp_path: Path) -> None:
    report = refresh_latest_nse_daily_reports(
        raw_root=str(tmp_path / "raw"),
        manifest_file=str(tmp_path / "manifest.json"),
        holiday_file=str(tmp_path / "holidays.json"),
        now=datetime(2026, 6, 8, 9, tzinfo=ZoneInfo("Asia/Kolkata")),
        fetch_bytes=lambda url: _zip_payload(Path(url).stem),
    )

    assert report.market_date == "2026-06-05"


def test_refreshes_bounded_session_history(tmp_path: Path) -> None:
    report = refresh_nse_daily_report_history(
        sessions=3,
        raw_root=str(tmp_path / "raw"),
        manifest_file=str(tmp_path / "manifest.json"),
        holiday_file=str(tmp_path / "holidays.json"),
        now=datetime(2026, 6, 8, 20, tzinfo=ZoneInfo("Asia/Kolkata")),
        fetch_bytes=lambda url: _zip_payload(Path(url).stem),
    )

    assert report.sessions == 3
    assert report.market_from == "2026-06-04"
    assert report.market_to == "2026-06-08"
    assert report.downloaded == 6
    assert report.unavailable_dates == ()


def test_history_skips_unavailable_official_dates(tmp_path: Path) -> None:
    unavailable = "20260605"

    def fetch(url: str) -> bytes:
        if unavailable in url:
            raise HTTPError(url, 404, "missing", {}, None)
        return _zip_payload(Path(url).stem)

    report = refresh_nse_daily_report_history(
        sessions=2,
        raw_root=str(tmp_path / "raw"),
        manifest_file=str(tmp_path / "manifest.json"),
        holiday_file=str(tmp_path / "holidays.json"),
        now=datetime(2026, 6, 7, 10, tzinfo=ZoneInfo("Asia/Kolkata")),
        fetch_bytes=fetch,
    )

    assert report.sessions == 2
    assert report.unavailable_dates == ("2026-06-05",)
    assert not (tmp_path / "raw" / unavailable).exists()
