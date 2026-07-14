from __future__ import annotations

import csv
import io
import zipfile
from collections.abc import Iterator
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import TextIO


class BseUdiffError(ValueError):
    """Raised when a file is not a valid BSE UDiFF bhav copy."""


_REQUIRED_COLUMNS = {
    "TradDt",
    "Sgmt",
    "Src",
    "FinInstrmId",
    "TckrSymb",
    "OpnPric",
    "HghPric",
    "LwPric",
    "ClsPric",
    "TtlTradgVol",
}

_DECIMAL_COLUMNS = {
    "StrkPric",
    "OpnPric",
    "HghPric",
    "LwPric",
    "ClsPric",
    "LastPric",
    "PrvsClsgPric",
    "UndrlygPric",
    "SttlmPric",
    "OpnIntrst",
    "ChngInOpnIntrst",
    "TtlTradgVol",
    "TtlTrfVal",
    "TtlNbOfTxsExctd",
    "NewBrdLotQty",
}

_DATE_COLUMNS = {"TradDt", "BizDt", "XpryDt", "FininstrmActlXpryDt"}


def _open_csv(path: Path) -> tuple[TextIO, zipfile.ZipFile | None]:
    if path.suffix.lower() != ".zip":
        return path.open("r", encoding="utf-8-sig", newline=""), None

    archive = zipfile.ZipFile(path)
    members = [
        name for name in archive.namelist()
        if not name.endswith("/") and name.lower().endswith(".csv")
    ]
    if len(members) != 1:
        archive.close()
        raise BseUdiffError(
            f"Expected exactly one CSV in {path.name}; found {len(members)}"
        )
    stream = io.TextIOWrapper(
        archive.open(members[0]), encoding="utf-8-sig", newline=""
    )
    return stream, archive


def _parse_date(value: str, column: str) -> date | None:
    value = value.strip()
    if not value:
        return None
    for pattern in ("%Y-%m-%d", "%d-%m-%Y", "%d-%b-%Y", "%Y%m%d"):
        try:
            return datetime.strptime(value, pattern).date()
        except ValueError:
            pass
    raise BseUdiffError(f"Invalid {column} value: {value!r}")


def _parse_decimal(value: str, column: str) -> Decimal | None:
    value = value.strip().replace(",", "")
    if not value:
        return None
    try:
        return Decimal(value)
    except InvalidOperation as exc:
        raise BseUdiffError(f"Invalid {column} value: {value!r}") from exc


def iter_bse_udiff(path: str | Path) -> Iterator[dict[str, object]]:
    """Yield typed rows from an official BSE UDiFF bhav-copy CSV or ZIP."""
    source_path = Path(path)
    stream, archive = _open_csv(source_path)
    seen: set[tuple[object, ...]] = set()
    try:
        reader = csv.DictReader(stream)
        columns = set(reader.fieldnames or ())
        missing = sorted(_REQUIRED_COLUMNS - columns)
        if missing:
            raise BseUdiffError(
                f"{source_path.name} is missing UDiFF columns: {', '.join(missing)}"
            )

        for line_number, raw in enumerate(reader, start=2):
            source = (raw.get("Src") or "").strip().upper()
            if source not in {"BSE", "B"}:
                raise BseUdiffError(
                    f"Row {line_number} has non-BSE source {source!r}"
                )

            row: dict[str, object] = {}
            for column, value in raw.items():
                value = value or ""
                if column in _DATE_COLUMNS:
                    row[column] = _parse_date(value, column)
                elif column in _DECIMAL_COLUMNS:
                    row[column] = _parse_decimal(value, column)
                else:
                    row[column] = value.strip()

            key = (
                row.get("TradDt"),
                row.get("Sgmt"),
                row.get("FinInstrmId"),
                row.get("XpryDt"),
                row.get("StrkPric"),
                row.get("OptnTp"),
            )
            if key in seen:
                raise BseUdiffError(
                    f"Duplicate instrument row at line {line_number}: {key}"
                )
            seen.add(key)
            yield row
    finally:
        stream.close()
        if archive is not None:
            archive.close()


def load_bse_udiff(path: str | Path) -> list[dict[str, object]]:
    return list(iter_bse_udiff(path))


def export_bse_cash_candle_csv(
    source_file: str | Path,
    output_file: str | Path,
) -> int:
    """Convert BSE cash-market UDiFF rows to the generic daily candle schema."""
    output = Path(output_file)
    output.parent.mkdir(parents=True, exist_ok=True)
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
    exported = 0
    with output.open("w", encoding="utf-8", newline="") as destination:
        writer = csv.DictWriter(destination, fieldnames=columns)
        writer.writeheader()
        for row in iter_bse_udiff(source_file):
            if row["Sgmt"] != "CM":
                continue
            volume = row["TtlTradgVol"] or Decimal(0)
            turnover = row.get("TtlTrfVal") or Decimal(0)
            vwap = turnover / volume if volume else row["ClsPric"]
            writer.writerow(
                {
                    "symbol": row["TckrSymb"],
                    "interval_start": f"{row['TradDt'].isoformat()}T15:30:00",
                    "interval_seconds": 86400,
                    "open": row["OpnPric"],
                    "high": row["HghPric"],
                    "low": row["LwPric"],
                    "close": row["ClsPric"],
                    "volume_delta": int(volume),
                    "oi": 0,
                    "vwap": vwap,
                }
            )
            exported += 1
    return exported
