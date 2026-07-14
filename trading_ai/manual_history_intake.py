from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
import hashlib
import json
from pathlib import Path
import shutil


@dataclass(frozen=True)
class ManualHistoryIntakeReport:
    raw_file: str
    manifest_file: str
    sha256: str
    status: str


def register_manual_history_file(
    *,
    source_file: str,
    raw_root: str,
    manifest_file: str,
    exchange: str,
    dataset: str,
    source_url: str,
    market_from: str,
    market_to: str,
) -> ManualHistoryIntakeReport:
    source = Path(source_file)
    if not source.is_file():
        raise ValueError(f"Historical source file does not exist: {source}")
    exchange_key = _safe_key(exchange)
    dataset_key = _safe_key(dataset)
    if not source_url.startswith("https://"):
        raise ValueError("Historical source URL must use HTTPS.")
    datetime.fromisoformat(market_from)
    datetime.fromisoformat(market_to)
    if market_from > market_to:
        raise ValueError("Historical market-from date must not exceed market-to date.")

    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    destination = Path(raw_root) / exchange_key / dataset_key / source.name
    destination.parent.mkdir(parents=True, exist_ok=True)
    status = "registered"
    if destination.exists():
        if hashlib.sha256(destination.read_bytes()).hexdigest() != digest:
            raise ValueError(f"Historical raw-file conflict: {destination}")
        status = "duplicate"
    else:
        shutil.copy2(source, destination)

    manifest_path = Path(manifest_file)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    records = _read_manifest(manifest_path)
    record = {
        "exchange": exchange_key,
        "dataset": dataset_key,
        "source_url": source_url,
        "market_from": market_from,
        "market_to": market_to,
        "raw_file": str(destination),
        "sha256": digest,
        "registered_at": datetime.now().isoformat(),
    }
    if not any(row.get("sha256") == digest and row.get("raw_file") == str(destination) for row in records):
        records.append(record)
        manifest_path.write_text(
            json.dumps(records, indent=2, sort_keys=True),
            encoding="utf-8",
        )
    return ManualHistoryIntakeReport(
        raw_file=str(destination),
        manifest_file=str(manifest_path),
        sha256=digest,
        status=status,
    )


def _safe_key(value: str) -> str:
    key = value.strip().lower().replace("-", "_").replace(" ", "_")
    if not key or not key.replace("_", "").isalnum():
        raise ValueError(f"Invalid historical intake key: {value}")
    return key


def _read_manifest(path: Path) -> list[dict]:
    if not path.exists():
        return []
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise ValueError("Historical intake manifest must contain a JSON list.")
    return payload
