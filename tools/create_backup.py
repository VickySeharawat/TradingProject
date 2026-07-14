from __future__ import annotations

from contextlib import closing

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile


ROOT = Path(__file__).resolve().parents[1]
BACKUP_DIR = ROOT / "backups"
EXCLUDED_DIRS = {
    ".git",
    ".pytest_cache",
    "__pycache__",
    "backups",
    "node_modules",
    "dist",
    "test-results",
    "test-results-fullstack",
}
EXCLUDED_SUFFIXES = {
    ".pyc",
    ".pyo",
}
EXCLUDED_FILES = {
    "local_secrets.json",
    "data/nse_live_ticks.jsonl",
}
EXCLUDED_PREFIXES = {
    "data/history/raw/",
    "data/history/normalized/",
    "data/history/datasets/",
}
SQLITE_SUFFIXES = {".db", ".sqlite", ".sqlite3"}


def should_include(path: Path) -> bool:
    relative = path.relative_to(ROOT).as_posix()
    if path.name == "local_secrets.json":
        return False
    if relative in EXCLUDED_FILES:
        return False
    if any(relative.startswith(prefix) for prefix in EXCLUDED_PREFIXES):
        return False
    if path.suffix in EXCLUDED_SUFFIXES:
        return False
    return not any(part in EXCLUDED_DIRS for part in Path(relative).parts)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _sqlite_snapshot(source: Path, destination: Path) -> None:
    """Create a transactionally consistent SQLite snapshot using its backup API."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    source_uri = f"file:{source.resolve().as_posix()}?mode=ro"
    try:
        with closing(sqlite3.connect(source_uri, uri=True)) as source_db:
            with closing(sqlite3.connect(destination)) as destination_db:
                source_db.backup(destination_db)
                integrity = destination_db.execute("PRAGMA integrity_check").fetchone()
                if not integrity or integrity[0] != "ok":
                    raise RuntimeError(f"SQLite integrity check failed for {source}")
    except sqlite3.Error as exc:
        raise RuntimeError(f"Unable to snapshot SQLite database {source}: {exc}") from exc


def create_backup() -> Path:
    """Back up source plus recoverable operational state, excluding secrets and raw datasets."""
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    created_at = datetime.now(timezone.utc)
    timestamp = created_at.strftime("%Y%m%d_%H%M%S")
    backup_path = BACKUP_DIR / f"trading_project_backup_{timestamp}.zip"
    manifest_files: list[dict[str, object]] = []
    sqlite_snapshots: list[str] = []

    with TemporaryDirectory(prefix="trading-project-backup-") as temp_dir_name:
        temp_dir = Path(temp_dir_name)
        with ZipFile(backup_path, "w", compression=ZIP_DEFLATED) as archive:
            for path in sorted(ROOT.rglob("*")):
                if not path.is_file() or not should_include(path):
                    continue
                relative = path.relative_to(ROOT)
                archived_source = path
                if path.suffix.lower() in SQLITE_SUFFIXES:
                    archived_source = temp_dir / relative
                    _sqlite_snapshot(path, archived_source)
                    sqlite_snapshots.append(relative.as_posix())
                archive.write(archived_source, relative)
                manifest_files.append({
                    "path": relative.as_posix(),
                    "size_bytes": archived_source.stat().st_size,
                    "sha256": _sha256(archived_source),
                    "sqlite_snapshot": path.suffix.lower() in SQLITE_SUFFIXES,
                })

            manifest = {
                "schema_version": "trading_project_backup.v2",
                "created_at": created_at.isoformat(),
                "source_root": ROOT.name,
                "file_count": len(manifest_files),
                "sqlite_snapshots": sqlite_snapshots,
                "excluded": {
                    "secrets": ["local_secrets.json"],
                    "raw_market_data_prefixes": sorted(EXCLUDED_PREFIXES),
                },
                "files": manifest_files,
            }
            archive.writestr("backup_manifest.json", json.dumps(manifest, indent=2) + "\n")

    return backup_path


if __name__ == "__main__":
    print(create_backup())
