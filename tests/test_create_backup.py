from __future__ import annotations

from contextlib import closing

import json
import sqlite3
from zipfile import ZipFile

import tools.create_backup as backup
from tools.create_backup import ROOT, should_include


def test_backup_excludes_secrets_and_raw_ticks_but_keeps_operational_state() -> None:
    assert not should_include(ROOT / "data" / "nse_live_ticks.jsonl")
    assert not should_include(ROOT / "local_secrets.json")
    assert should_include(ROOT / "data" / "paper_positions.json")
    assert should_include(ROOT / "data" / "trade_journal.jsonl")
    assert should_include(ROOT / "trading_ai" / "models.py")


def test_backup_creates_consistent_sqlite_snapshot_and_manifest(tmp_path, monkeypatch) -> None:
    project = tmp_path / "project"
    data = project / "data"
    data.mkdir(parents=True)
    database = data / "strategies.sqlite3"
    with closing(sqlite3.connect(database)) as connection:
        connection.execute("CREATE TABLE revisions (id INTEGER PRIMARY KEY, name TEXT NOT NULL)")
        connection.execute("INSERT INTO revisions(name) VALUES ('paper-v1')")
        connection.commit()
    (data / "paper_positions.json").write_text('{"positions": []}\n', encoding="utf-8")
    (project / "local_secrets.json").write_text('{"TOKEN": "secret"}\n', encoding="utf-8")

    monkeypatch.setattr(backup, "ROOT", project)
    monkeypatch.setattr(backup, "BACKUP_DIR", project / "backups")
    path = backup.create_backup()

    with ZipFile(path) as archive:
        names = set(archive.namelist())
        assert "data/strategies.sqlite3" in names
        assert "data/paper_positions.json" in names
        assert "local_secrets.json" not in names
        manifest = json.loads(archive.read("backup_manifest.json"))
        assert manifest["schema_version"] == "trading_project_backup.v2"
        assert manifest["sqlite_snapshots"] == ["data/strategies.sqlite3"]

        restored = tmp_path / "restored.sqlite3"
        restored.write_bytes(archive.read("data/strategies.sqlite3"))
    with closing(sqlite3.connect(restored)) as connection:
        assert connection.execute("SELECT name FROM revisions").fetchone() == ("paper-v1",)
