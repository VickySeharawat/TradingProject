from __future__ import annotations

import csv
from dataclasses import asdict, dataclass
from datetime import datetime
import json
from pathlib import Path


@dataclass(frozen=True)
class OfficialIndexEodRow:
    symbol: str
    observation_date: str
    open: float
    high: float
    low: float
    close: float
    volume: int
    turnover: float


@dataclass(frozen=True)
class OfficialIndexImportReport:
    imported: int
    duplicates: int
    conflicts: int
    rejected: int
    output_file: str


@dataclass(frozen=True)
class OfficialIndexCandleExportReport:
    exported: int
    rejected: int
    output_file: str


def import_official_index_csv(
    *,
    source_file: str,
    symbol: str,
    output_file: str,
    replace_conflicts: bool = False,
) -> OfficialIndexImportReport:
    output = Path(output_file)
    existing = {
        (row["symbol"], row["observation_date"]): row
        for row in _read_jsonl(output)
    }
    imported = duplicates = conflicts = rejected = 0
    with Path(source_file).open("r", encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        for raw in reader:
            try:
                row = _parse_row(raw, symbol)
            except (KeyError, TypeError, ValueError):
                rejected += 1
                continue
            payload = asdict(row)
            key = (row.symbol, row.observation_date)
            previous = existing.get(key)
            if previous is None:
                existing[key] = payload
                imported += 1
            elif previous == payload:
                duplicates += 1
            else:
                conflicts += 1
                if replace_conflicts:
                    existing[key] = payload
    _replace_jsonl(
        output,
        sorted(existing.values(), key=lambda row: (row["symbol"], row["observation_date"])),
    )
    return OfficialIndexImportReport(
        imported=imported,
        duplicates=duplicates,
        conflicts=conflicts,
        rejected=rejected,
        output_file=output_file,
    )


def export_official_index_candle_csv(
    *,
    source_file: str,
    symbol: str,
    output_file: str,
) -> OfficialIndexCandleExportReport:
    """Convert an official NSE index/VIX CSV to the generic candle contract."""
    output = Path(output_file)
    output.parent.mkdir(parents=True, exist_ok=True)
    exported = rejected = 0
    columns = [
        "symbol",
        "interval_start",
        "interval_seconds",
        "open",
        "high",
        "low",
        "close",
        "volume_delta",
        "oi",
        "vwap",
    ]
    with (
        Path(source_file).open("r", encoding="utf-8-sig", newline="") as source,
        output.open("w", encoding="utf-8", newline="") as destination,
    ):
        reader = csv.DictReader(source)
        writer = csv.DictWriter(destination, fieldnames=columns)
        writer.writeheader()
        for raw in reader:
            try:
                row = _parse_row(raw, symbol)
            except (KeyError, TypeError, ValueError):
                rejected += 1
                continue
            writer.writerow(
                {
                    "symbol": row.symbol,
                    "interval_start": f"{row.observation_date}T15:30:00",
                    "interval_seconds": 86400,
                    "open": row.open,
                    "high": row.high,
                    "low": row.low,
                    "close": row.close,
                    "volume_delta": row.volume,
                    "oi": 0,
                    # Official index/VIX history has no VWAP. Close is the
                    # neutral fallback required by the generic candle schema.
                    "vwap": row.close,
                }
            )
            exported += 1
    return OfficialIndexCandleExportReport(
        exported=exported,
        rejected=rejected,
        output_file=output_file,
    )


def _parse_row(raw: dict[str, str], symbol: str) -> OfficialIndexEodRow:
    normalized = {_key(name): value.strip() for name, value in raw.items() if name}
    date_value = _value(normalized, "date", "indexdate", "historicaldate")
    observation_date = _date(date_value)
    open_price = float(_value(normalized, "open", "openindexvalue"))
    high = float(_value(normalized, "high", "highindexvalue"))
    low = float(_value(normalized, "low", "lowindexvalue"))
    close = float(_value(normalized, "close", "closingindexvalue"))
    if high < max(open_price, low, close) or low > min(open_price, high, close):
        raise ValueError("Official index OHLC values are inconsistent.")
    return OfficialIndexEodRow(
        symbol=symbol.strip().upper().replace(" ", "_"),
        observation_date=observation_date,
        open=open_price,
        high=high,
        low=low,
        close=close,
        volume=int(float(_optional(normalized, "sharestraded", "volume") or 0)),
        turnover=float(
            _optional(normalized, "turnover", "turnoverrscr", "turnovercr") or 0
        ),
    )


def _date(value: str) -> str:
    for pattern in ("%d-%b-%Y", "%d-%m-%Y", "%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(value, pattern).date().isoformat()
        except ValueError:
            continue
    raise ValueError(f"Unsupported official index date: {value}")


def _key(value: str) -> str:
    return "".join(character for character in value.lower() if character.isalnum())


def _value(row: dict[str, str], *names: str) -> str:
    value = _optional(row, *names)
    if value is None or value == "":
        raise ValueError(f"Missing official index column: {names[0]}")
    return value.replace(",", "")


def _optional(row: dict[str, str], *names: str) -> str | None:
    for name in names:
        if name in row:
            return row[name].replace(",", "")
    return None


def _read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def _replace_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows),
        encoding="utf-8",
    )
    temporary.replace(path)
