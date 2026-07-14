from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
import shutil


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Archive paper-trading state and reset daily files."
    )
    parser.add_argument("--journal-file", default="data/trade_journal.jsonl")
    parser.add_argument("--positions-file", default="data/paper_positions.json")
    parser.add_argument("--reports-dir", default="reports")
    parser.add_argument("--archive-root", default="daily_archives")
    parser.add_argument("--archive-name", default=None)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--clear-reports",
        action="store_true",
        help="Remove archived files from the reports directory after archiving.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    archive_path = archive_daily_state(
        journal_file=Path(args.journal_file),
        positions_file=Path(args.positions_file),
        reports_dir=Path(args.reports_dir),
        archive_root=Path(args.archive_root),
        archive_name=args.archive_name,
        clear_reports=args.clear_reports,
        dry_run=args.dry_run,
    )
    print(archive_path)


def archive_daily_state(
    journal_file: Path,
    positions_file: Path,
    reports_dir: Path,
    archive_root: Path,
    archive_name: str | None = None,
    clear_reports: bool = False,
    dry_run: bool = False,
) -> Path:
    archive_path = archive_root / (archive_name or _archive_name())
    files_to_archive = _state_files(journal_file, positions_file, reports_dir)
    manifest = {
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "dry_run": dry_run,
        "archived_files": [str(path) for path in files_to_archive],
        "reset_files": [str(journal_file), str(positions_file)],
        "cleared_reports": [
            str(path)
            for path in files_to_archive
            if clear_reports and _is_inside(path, reports_dir)
        ],
    }

    if dry_run:
        return archive_path

    archive_path.mkdir(parents=True, exist_ok=False)
    for source in files_to_archive:
        destination = archive_path / _archive_relative_path(source)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)

    (archive_path / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    _reset_journal(journal_file)
    _reset_positions(positions_file)
    if clear_reports:
        for report_file in files_to_archive:
            if _is_inside(report_file, reports_dir):
                report_file.unlink()

    return archive_path


def _state_files(
    journal_file: Path,
    positions_file: Path,
    reports_dir: Path,
) -> list[Path]:
    files = []
    for path in [journal_file, positions_file]:
        if path.is_file():
            files.append(path)
    if reports_dir.is_dir():
        files.extend(path for path in sorted(reports_dir.iterdir()) if path.is_file())
    return files


def _reset_journal(journal_file: Path) -> None:
    journal_file.parent.mkdir(parents=True, exist_ok=True)
    journal_file.write_text("", encoding="utf-8")


def _reset_positions(positions_file: Path) -> None:
    positions_file.parent.mkdir(parents=True, exist_ok=True)
    positions_file.write_text("[]\n", encoding="utf-8")


def _archive_name() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def _archive_relative_path(path: Path) -> Path:
    if not path.is_absolute():
        return path
    return Path(path.parent.name) / path.name


def _is_inside(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
    except ValueError:
        return False
    return True


if __name__ == "__main__":
    main()
