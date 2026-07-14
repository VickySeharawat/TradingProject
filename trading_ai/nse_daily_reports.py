from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
import hashlib
import json
from pathlib import Path
from typing import Callable
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo
from zipfile import BadZipFile, ZipFile


IST = ZoneInfo("Asia/Kolkata")
REPORT_READY_TIME = time(18, 30)


@dataclass(frozen=True)
class NseDailyReportRefresh:
    market_date: str
    downloaded: int
    existing: int
    files: tuple[str, ...]
    manifest_file: str


@dataclass(frozen=True)
class NseDailyReportHistoryRefresh:
    sessions: int
    market_from: str
    market_to: str
    downloaded: int
    existing: int
    files: int
    unavailable_dates: tuple[str, ...]
    manifest_file: str


def refresh_latest_nse_daily_reports(
    *,
    raw_root: str,
    manifest_file: str,
    holiday_file: str,
    now: datetime | None = None,
    fetch_bytes: Callable[[str], bytes] | None = None,
    lookback_days: int = 10,
) -> NseDailyReportRefresh:
    if lookback_days <= 0:
        raise ValueError("NSE report lookback must be greater than zero.")
    holidays = _read_holidays(holiday_file)
    reference = (now or datetime.now(IST)).astimezone(IST)
    candidate = _latest_completed_session(reference, holidays)
    fetch = fetch_bytes or _fetch_bytes
    last_error: Exception | None = None

    for _ in range(lookback_days):
        if _is_session(candidate, holidays):
            try:
                return _download_session(
                    market_date=candidate,
                    raw_root=raw_root,
                    manifest_file=manifest_file,
                    fetch_bytes=fetch,
                )
            except HTTPError as error:
                if error.code != 404:
                    raise
                last_error = error
                _remove_empty_session_dir(raw_root, candidate)
        candidate -= timedelta(days=1)
    raise RuntimeError("No NSE daily reports were available in the lookback window.") from last_error


def refresh_nse_daily_report_history(
    *,
    sessions: int,
    raw_root: str,
    manifest_file: str,
    holiday_file: str,
    now: datetime | None = None,
    fetch_bytes: Callable[[str], bytes] | None = None,
) -> NseDailyReportHistoryRefresh:
    if sessions <= 0:
        raise ValueError("NSE report history sessions must be greater than zero.")
    holidays = _read_holidays(holiday_file)
    reference = (now or datetime.now(IST)).astimezone(IST)
    candidate = _latest_completed_session(reference, holidays)
    fetch = fetch_bytes or _fetch_bytes
    reports = []
    unavailable_dates = []
    checked_days = 0
    maximum_checked_days = sessions * 4
    while len(reports) < sessions:
        if checked_days >= maximum_checked_days:
            raise RuntimeError(
                f"Only {len(reports)}/{sessions} NSE report sessions were available "
                f"within {maximum_checked_days} calendar days."
            )
        if _is_session(candidate, holidays):
            try:
                reports.append(
                    _download_session(
                        market_date=candidate,
                        raw_root=raw_root,
                        manifest_file=manifest_file,
                        fetch_bytes=fetch,
                    )
                )
            except HTTPError as error:
                if error.code != 404:
                    raise
                unavailable_dates.append(candidate.isoformat())
                _remove_empty_session_dir(raw_root, candidate)
        candidate -= timedelta(days=1)
        checked_days += 1
    dates = sorted(report.market_date for report in reports)
    return NseDailyReportHistoryRefresh(
        sessions=len(reports),
        market_from=dates[0],
        market_to=dates[-1],
        downloaded=sum(report.downloaded for report in reports),
        existing=sum(report.existing for report in reports),
        files=sum(len(report.files) for report in reports),
        unavailable_dates=tuple(unavailable_dates),
        manifest_file=manifest_file,
    )


def _download_session(
    *,
    market_date: date,
    raw_root: str,
    manifest_file: str,
    fetch_bytes: Callable[[str], bytes],
) -> NseDailyReportRefresh:
    date_key = market_date.strftime("%Y%m%d")
    destination_dir = Path(raw_root) / date_key
    destination_dir.mkdir(parents=True, exist_ok=True)
    entries = []
    for segment in ("CM", "FO"):
        name = f"BhavCopy_NSE_{segment}_0_0_0_{date_key}_F_0000.csv.zip"
        url = f"https://nsearchives.nseindia.com/content/{segment.lower()}/{name}"
        destination = destination_dir / name
        if destination.exists():
            payload = destination.read_bytes()
            _validate_zip(payload, name)
            status = "existing"
        else:
            payload = fetch_bytes(url)
            _validate_zip(payload, name)
            status = "downloaded"
        entries.append((segment, name, url, destination, payload, status))

    files = []
    records = []
    downloaded = existing = 0
    for segment, name, url, destination, payload, status in entries:
        if status == "downloaded":
            temporary = destination.with_suffix(destination.suffix + ".tmp")
            temporary.write_bytes(payload)
            temporary.replace(destination)
            downloaded += 1
        else:
            existing += 1
        files.append(str(destination))
        records.append(
            {
                "exchange": "nse",
                "dataset": f"{segment.lower()}_udiff_bhavcopy",
                "market_date": market_date.isoformat(),
                "source_url": url,
                "raw_file": str(destination),
                "sha256": hashlib.sha256(payload).hexdigest(),
                "bytes": len(payload),
            }
        )
    _update_manifest(Path(manifest_file), records)
    return NseDailyReportRefresh(
        market_date=market_date.isoformat(),
        downloaded=downloaded,
        existing=existing,
        files=tuple(files),
        manifest_file=manifest_file,
    )


def _latest_completed_session(reference: datetime, holidays: set[date]) -> date:
    candidate = reference.date()
    if not _is_session(candidate, holidays) or reference.time() < REPORT_READY_TIME:
        candidate -= timedelta(days=1)
    while not _is_session(candidate, holidays):
        candidate -= timedelta(days=1)
    return candidate


def _is_session(value: date, holidays: set[date]) -> bool:
    return value.weekday() < 5 and value not in holidays


def _remove_empty_session_dir(raw_root: str, market_date: date) -> None:
    path = Path(raw_root) / market_date.strftime("%Y%m%d")
    if path.is_dir() and not any(path.iterdir()):
        path.rmdir()


def _read_holidays(file_path: str) -> set[date]:
    path = Path(file_path)
    if not path.exists():
        return set()
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise ValueError("NSE holiday file must contain a JSON list.")
    return {date.fromisoformat(str(value)) for value in payload}


def _validate_zip(payload: bytes, name: str) -> None:
    from io import BytesIO

    try:
        with ZipFile(BytesIO(payload)) as archive:
            if not archive.namelist() or archive.testzip() is not None:
                raise ValueError(f"NSE report archive failed integrity validation: {name}")
    except BadZipFile as error:
        raise ValueError(f"NSE report is not a valid ZIP archive: {name}") from error


def _update_manifest(path: Path, records: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = []
    if path.exists():
        existing = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(existing, list):
            raise ValueError("NSE daily-report manifest must contain a JSON list.")
    by_file = {str(row["raw_file"]): row for row in existing}
    for record in records:
        by_file[str(record["raw_file"])] = record
    path.write_text(
        json.dumps(sorted(by_file.values(), key=lambda row: row["raw_file"]), indent=2),
        encoding="utf-8",
    )


def _fetch_bytes(url: str) -> bytes:
    request = Request(
        url,
        headers={
            "User-Agent": "TradingAgentHistoricalRefresh/1.0",
            "Accept": "application/zip,*/*",
        },
    )
    with urlopen(request, timeout=20.0) as response:
        return response.read()
