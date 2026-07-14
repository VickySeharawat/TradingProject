from __future__ import annotations

import json
from pathlib import Path

import pytest

from trading_ai.manual_history_intake import register_manual_history_file


def test_registers_and_deduplicates_manual_file(tmp_path: Path) -> None:
    source = tmp_path / "index.csv"
    source.write_text("date,close\n2026-06-05,23366.7\n", encoding="utf-8")
    kwargs = {
        "source_file": str(source),
        "raw_root": str(tmp_path / "raw"),
        "manifest_file": str(tmp_path / "manifest.json"),
        "exchange": "NSE",
        "dataset": "index",
        "source_url": "https://www.nseindia.com/example",
        "market_from": "2026-06-05",
        "market_to": "2026-06-05",
    }

    first = register_manual_history_file(**kwargs)
    second = register_manual_history_file(**kwargs)

    assert first.status == "registered"
    assert second.status == "duplicate"
    assert Path(first.raw_file).read_bytes() == source.read_bytes()
    assert len(json.loads(Path(first.manifest_file).read_text(encoding="utf-8"))) == 1


def test_rejects_conflicting_raw_file(tmp_path: Path) -> None:
    source = tmp_path / "bhav.csv"
    source.write_text("first", encoding="utf-8")
    kwargs = {
        "source_file": str(source),
        "raw_root": str(tmp_path / "raw"),
        "manifest_file": str(tmp_path / "manifest.json"),
        "exchange": "bse",
        "dataset": "bhavcopy",
        "source_url": "https://www.bseindia.com/example",
        "market_from": "2026-06-05",
        "market_to": "2026-06-05",
    }
    register_manual_history_file(**kwargs)
    source.write_text("changed", encoding="utf-8")

    with pytest.raises(ValueError, match="raw-file conflict"):
        register_manual_history_file(**kwargs)
