from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
import hashlib
import json
from pathlib import Path
from typing import Callable
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

from trading_ai.bse_udiff import iter_bse_udiff


IST = ZoneInfo("Asia/Kolkata")
REPORT_READY_TIME = time(18, 30)
METADATA_URL = "https://api.bseindia.com/BseIndiaAPI/api/GetBhavcopydata/w"
DOWNLOAD_ROOT = "https://www.bseindia.com/download/BhavCopy/Equity"


@dataclass(frozen=True)
class BseDailyReportRefresh:
    market_date: str
    downloaded: int
    existing: int
    rows: int
    file: str
    manifest_file: str


def refresh_latest_bse_daily_report(
    *,
    raw_root: str,
    manifest_file: str,
    holiday_file: str,
    now: datetime | None = None,
    fetch_json: Callable[[str], dict] | None = None,
    fetch_bytes: Callable[[str], bytes] | None = None,
    lookback_days: int = 10,
) -> BseDailyReportRefresh:
    if lookback_days <= 0:
        raise ValueError("BSE report lookback must be greater than zero.")
    holidays = _read_holidays(holiday_file)
    reference = (now or datetime.now(IST)).astimezone(IST)
    candidate = _latest_completed_session(reference, holidays)
    get_json = fetch_json or _fetch_json
    get_bytes = fetch_bytes or _fetch_bytes

    for _ in range(lookback_days):
        if _is_session(candidate, holidays):
            metadata_url = METADATA_URL + "?" + urlencode(
                {
                    "flag": "1",
                    "segment": "equity",
                    "date": candidate.strftime("%Y%m%d"),
                }
            )
            payload = get_json(metadata_url)
            records = payload.get("dsedcudiff") or []
            record = next(
                (
                    item
                    for item in records
                    if str(item.get("Filetype", "")).upper() == "EQ"
                ),
                None,
            )
            if record:
                return _download_report(
                    market_date=candidate,
                    filename=str(record["filename"]),
                    raw_root=raw_root,
                    manifest_file=manifest_file,
                    fetch_bytes=get_bytes,
                )
        candidate -= timedelta(days=1)
    raise RuntimeError("No BSE cash UDiFF report was available in the lookback window.")


def _download_report(
    *,
    market_date: date,
    filename: str,
    raw_root: str,
    manifest_file: str,
    fetch_bytes: Callable[[str], bytes],
) -> BseDailyReportRefresh:
    destination_dir = Path(raw_root) / market_date.strftime("%Y%m%d")
    destination_dir.mkdir(parents=True, exist_ok=True)
    destination = destination_dir / filename
    source_url = f"{DOWNLOAD_ROOT}/{filename}"
    if destination.exists():
        rows = sum(1 for _ in iter_bse_udiff(destination))
        payload = destination.read_bytes()
        downloaded, existing = 0, 1
    else:
        payload = fetch_bytes(source_url)
        temporary = destination.with_suffix(destination.suffix + ".tmp")
        temporary.write_bytes(payload)
        try:
            rows = sum(1 for _ in iter_bse_udiff(temporary))
            temporary.replace(destination)
        finally:
            temporary.unlink(missing_ok=True)
        downloaded, existing = 1, 0

    _update_manifest(
        Path(manifest_file),
        {
            "exchange": "bse",
            "dataset": "cm_udiff_bhavcopy",
            "market_date": market_date.isoformat(),
            "source_url": source_url,
            "raw_file": str(destination),
            "sha256": hashlib.sha256(payload).hexdigest(),
            "bytes": len(payload),
            "rows": rows,
        },
    )
    return BseDailyReportRefresh(
        market_date=market_date.isoformat(),
        downloaded=downloaded,
        existing=existing,
        rows=rows,
        file=str(destination),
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


def _read_holidays(file_path: str) -> set[date]:
    path = Path(file_path)
    if not path.exists():
        return set()
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise ValueError("BSE holiday file must contain a JSON list.")
    return {date.fromisoformat(str(value)) for value in payload}


def _update_manifest(path: Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    if not isinstance(existing, list):
        raise ValueError("BSE daily-report manifest must contain a JSON list.")
    by_file = {str(row["raw_file"]): row for row in existing}
    by_file[str(record["raw_file"])] = record
    path.write_text(
        json.dumps(sorted(by_file.values(), key=lambda row: row["raw_file"]), indent=2),
        encoding="utf-8",
    )


def _fetch_json(url: str) -> dict:
    return json.loads(_fetch_bytes(url).decode("utf-8"))


def _fetch_bytes(url: str) -> bytes:
    request = Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 TradingAgentHistoricalRefresh/1.0",
            "Accept": "application/json,text/csv,*/*",
            "Referer": "https://www.bseindia.com/markets/MarketInfo/BhavCopy?ln=en-us",
        },
    )
    with urlopen(request, timeout=20.0) as response:
        return response.read()
