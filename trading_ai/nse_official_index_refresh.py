from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
import csv
from http.cookiejar import CookieJar
import hashlib
import json
from pathlib import Path
from typing import Callable
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, Request, build_opener
from zoneinfo import ZoneInfo

from trading_ai.data_engine.historical_backfill import HistoricalCandleBackfillImporter
from trading_ai.official_index_history import (
    export_official_index_candle_csv,
    import_official_index_csv,
)


IST = ZoneInfo("Asia/Kolkata")
REPORT_READY_TIME = time(18, 30)
INDEX_PAGE = "https://www.nseindia.com/reports-indices-historical-index-data"
VIX_PAGE = "https://www.nseindia.com/reports-indices-historical-vix"


@dataclass(frozen=True)
class NseOfficialIndexRefresh:
    market_date: str
    files: tuple[str, ...]
    index_rows_imported: int
    index_rows_existing: int
    candles_imported: int
    candles_existing: int
    manifest_file: str


def refresh_latest_nse_official_indices(
    *,
    raw_root: str,
    manifest_file: str,
    normalized_file: str,
    candle_file: str,
    holiday_file: str,
    now: datetime | None = None,
    fetch_json: Callable[[str], dict] | None = None,
    lookback_days: int = 10,
) -> NseOfficialIndexRefresh:
    if lookback_days <= 0:
        raise ValueError("NSE index lookback must be greater than zero.")
    holidays = _read_holidays(holiday_file)
    reference = (now or datetime.now(IST)).astimezone(IST)
    candidate = _latest_completed_session(reference, holidays)
    fetch = fetch_json

    for _ in range(lookback_days):
        if _is_session(candidate, holidays):
            existing = _candidate_files(Path(raw_root), candidate)
            if all(path.exists() for _, _, path in existing):
                return _hydrate_existing_candidate(
                    market_date=candidate,
                    files=existing,
                    manifest_file=manifest_file,
                    normalized_file=normalized_file,
                    candle_file=candle_file,
                )
            if fetch is None:
                fetch = _NseJsonSession().fetch
            records = _fetch_candidate(fetch, candidate)
            if all(rows for _, rows in records.values()):
                return _store_candidate(
                    market_date=candidate,
                    records=records,
                    raw_root=raw_root,
                    manifest_file=manifest_file,
                    normalized_file=normalized_file,
                    candle_file=candle_file,
                )
        candidate -= timedelta(days=1)
    raise RuntimeError("No complete NSE index/VIX history was available.")


def _candidate_files(
    raw_root: Path,
    market_date: date,
) -> list[tuple[str, str, Path]]:
    destination = raw_root / market_date.strftime("%Y%m%d")
    return [
        ("nifty_50", "NIFTY", destination / f"nifty_50_{market_date:%Y%m%d}.csv"),
        (
            "nifty_bank",
            "BANKNIFTY",
            destination / f"nifty_bank_{market_date:%Y%m%d}.csv",
        ),
        (
            "india_vix",
            "INDIA VIX",
            destination / f"india_vix_{market_date:%Y%m%d}.csv",
        ),
    ]


def _hydrate_existing_candidate(
    *,
    market_date: date,
    files: list[tuple[str, str, Path]],
    manifest_file: str,
    normalized_file: str,
    candle_file: str,
) -> NseOfficialIndexRefresh:
    manifest_records = []
    index_imported = index_existing = candles_imported = candles_existing = 0
    for dataset, symbol, path in files:
        payload = path.read_bytes()
        imported = import_official_index_csv(
            source_file=str(path),
            symbol=symbol,
            output_file=normalized_file,
            replace_conflicts=True,
        )
        index_imported += imported.imported
        index_existing += imported.duplicates
        if dataset != "india_vix":
            candle_csv = path.with_suffix(".candles.csv")
            try:
                export_official_index_candle_csv(
                    source_file=str(path),
                    symbol=symbol,
                    output_file=str(candle_csv),
                )
                hydrated = HistoricalCandleBackfillImporter().import_csv(
                    source_file=str(candle_csv),
                    candle_file=candle_file,
                )
            finally:
                candle_csv.unlink(missing_ok=True)
            candles_imported += hydrated.imported
            candles_existing += hydrated.duplicates
        manifest_records.append(
            {
                "exchange": "nse",
                "dataset": dataset,
                "market_date": market_date.isoformat(),
                "source_url": VIX_PAGE if dataset == "india_vix" else INDEX_PAGE,
                "raw_file": str(path),
                "sha256": hashlib.sha256(payload).hexdigest(),
                "bytes": len(payload),
            }
        )
    _update_manifest(Path(manifest_file), manifest_records)
    return NseOfficialIndexRefresh(
        market_date=market_date.isoformat(),
        files=tuple(str(path) for _, _, path in files),
        index_rows_imported=index_imported,
        index_rows_existing=index_existing,
        candles_imported=candles_imported,
        candles_existing=candles_existing,
        manifest_file=manifest_file,
    )


def _fetch_candidate(
    fetch: Callable[[str], dict],
    market_date: date,
) -> dict[str, tuple[str, list[dict]]]:
    day = market_date.strftime("%d-%m-%Y")
    result: dict[str, tuple[str, list[dict]]] = {}
    for api_name, source_symbol, live_symbol in (
        ("nifty_50", "NIFTY 50", "NIFTY"),
        ("nifty_bank", "NIFTY BANK", "BANKNIFTY"),
    ):
        url = (
            "https://www.nseindia.com/api/historicalOR/indicesHistory?"
            + urlencode({"indexType": source_symbol, "from": day, "to": day, "csv": "true"})
        )
        result[api_name] = (live_symbol, list(fetch(url).get("data") or []))
    vix_url = (
        "https://www.nseindia.com/api/historicalOR/vixhistory?"
        + urlencode({"from": day, "to": day, "csv": "true"})
    )
    result["india_vix"] = ("INDIA VIX", list(fetch(vix_url).get("data") or []))
    return result


def _store_candidate(
    *,
    market_date: date,
    records: dict[str, tuple[str, list[dict]]],
    raw_root: str,
    manifest_file: str,
    normalized_file: str,
    candle_file: str,
) -> NseOfficialIndexRefresh:
    destination_dir = Path(raw_root) / market_date.strftime("%Y%m%d")
    destination_dir.mkdir(parents=True, exist_ok=True)
    files = []
    manifest_records = []
    index_imported = index_existing = candles_imported = candles_existing = 0

    for dataset, (symbol, rows) in records.items():
        destination = destination_dir / f"{dataset}_{market_date:%Y%m%d}.csv"
        _write_official_csv(destination, rows, include_volume=dataset != "india_vix")
        payload = destination.read_bytes()
        files.append(str(destination))
        source_url = VIX_PAGE if dataset == "india_vix" else INDEX_PAGE
        manifest_records.append(
            {
                "exchange": "nse",
                "dataset": dataset,
                "market_date": market_date.isoformat(),
                "source_url": source_url,
                "raw_file": str(destination),
                "sha256": hashlib.sha256(payload).hexdigest(),
                "bytes": len(payload),
            }
        )
        imported = import_official_index_csv(
            source_file=str(destination),
            symbol=symbol,
            output_file=normalized_file,
            replace_conflicts=True,
        )
        index_imported += imported.imported
        index_existing += imported.duplicates
        if dataset == "india_vix":
            continue
        candle_csv = destination.with_suffix(".candles.csv")
        try:
            export_official_index_candle_csv(
                source_file=str(destination),
                symbol=symbol,
                output_file=str(candle_csv),
            )
            hydrated = HistoricalCandleBackfillImporter().import_csv(
                source_file=str(candle_csv),
                candle_file=candle_file,
            )
        finally:
            candle_csv.unlink(missing_ok=True)
        candles_imported += hydrated.imported
        candles_existing += hydrated.duplicates

    _update_manifest(Path(manifest_file), manifest_records)
    return NseOfficialIndexRefresh(
        market_date=market_date.isoformat(),
        files=tuple(files),
        index_rows_imported=index_imported,
        index_rows_existing=index_existing,
        candles_imported=candles_imported,
        candles_existing=candles_existing,
        manifest_file=manifest_file,
    )


def _write_official_csv(path: Path, rows: list[dict], *, include_volume: bool) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    headers = ["Date", "Open", "High", "Low", "Close"]
    if include_volume:
        headers += ["Shares Traded", "Turnover"]
    with temporary.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=headers)
        writer.writeheader()
        for row in rows:
            payload = {
                "Date": row["EOD_TIMESTAMP"],
                "Open": row["EOD_OPEN_INDEX_VAL"],
                "High": row["EOD_HIGH_INDEX_VAL"],
                "Low": row["EOD_LOW_INDEX_VAL"],
                "Close": row["EOD_CLOSE_INDEX_VAL"],
            }
            if include_volume:
                payload["Shares Traded"] = row.get("HIT_TRADED_QTY", 0)
                payload["Turnover"] = row.get("HIT_TURN_OVER", 0)
            writer.writerow(payload)
    if path.exists():
        if path.read_bytes() != temporary.read_bytes():
            temporary.unlink()
            raise ValueError(f"Official NSE raw-file conflict: {path}")
        temporary.unlink()
    else:
        temporary.replace(path)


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
        raise ValueError("NSE holiday file must contain a JSON list.")
    return {date.fromisoformat(str(value)) for value in payload}


def _update_manifest(path: Path, records: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    if not isinstance(existing, list):
        raise ValueError("NSE official-index manifest must contain a JSON list.")
    by_file = {str(row["raw_file"]): row for row in existing}
    for record in records:
        by_file[str(record["raw_file"])] = record
    path.write_text(
        json.dumps(sorted(by_file.values(), key=lambda row: row["raw_file"]), indent=2),
        encoding="utf-8",
    )


class _NseJsonSession:
    def __init__(self) -> None:
        self.opener = build_opener(HTTPCookieProcessor(CookieJar()))
        self.headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 Chrome/137.0 Safari/537.36",
            "Accept-Language": "en-US,en;q=0.9",
        }
        self._open(INDEX_PAGE)

    def fetch(self, url: str) -> dict:
        return json.loads(self._open(url).decode("utf-8"))

    def _open(self, url: str) -> bytes:
        request = Request(
            url,
            headers=self.headers
            | {
                "Accept": "application/json,text/plain,*/*",
                "Referer": INDEX_PAGE,
            },
        )
        with self.opener.open(request, timeout=20.0) as response:
            return response.read()
