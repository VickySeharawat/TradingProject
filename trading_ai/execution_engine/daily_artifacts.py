from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Literal, Protocol


DailyReportFormat = Literal["text", "json"]


class DailyRunReportOutput(Protocol):
    def to_text(self) -> str: ...

    def to_json(self) -> str: ...


def write_daily_run_artifact(
    report: DailyRunReportOutput,
    output_dir: str | Path = "reports",
    output_format: DailyReportFormat = "text",
    created_at: datetime | None = None,
) -> Path:
    output_path = daily_run_artifact_path(output_dir, output_format, created_at)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        _render_report(report, output_format) + "\n",
        encoding="utf-8",
    )
    return output_path


def daily_run_artifact_path(
    output_dir: str | Path = "reports",
    output_format: DailyReportFormat = "text",
    created_at: datetime | None = None,
) -> Path:
    timestamp = (created_at or datetime.now()).strftime("%Y%m%d_%H%M%S")
    extension = "json" if output_format == "json" else "txt"
    return Path(output_dir) / f"daily_paper_run_{timestamp}.{extension}"


def _render_report(
    report: DailyRunReportOutput,
    output_format: DailyReportFormat,
) -> str:
    if output_format == "json":
        return report.to_json()
    return report.to_text()
