from __future__ import annotations

from pathlib import Path

import trading_ai.nse_research_pipeline as pipeline


def test_cached_pipeline_skips_research_rebuild(monkeypatch, tmp_path: Path) -> None:
    class Normalization:
        cached = True
        archives = 40

    monkeypatch.setattr(
        pipeline,
        "normalize_nse_udiff_reports",
        lambda **_: Normalization(),
    )
    state = tmp_path / "normalization.json"
    state.write_text("{}", encoding="utf-8")
    outputs = [
        tmp_path / name
        for name in ("dataset", "manifest", "baseline", "model", "walk", "scenario")
    ]
    for output in outputs:
        output.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(
        pipeline,
        "build_eod_training_dataset",
        lambda **_: (_ for _ in ()).throw(AssertionError("unexpected rebuild")),
    )

    report = pipeline.refresh_nse_research_pipeline(
        raw_root=str(tmp_path),
        equity_candle_file=str(tmp_path / "equity.jsonl"),
        derivative_file=str(tmp_path / "derivatives.jsonl"),
        option_chain_file=str(tmp_path / "chains.jsonl"),
        normalization_state_file=str(state),
        dataset_file=str(outputs[0]),
        dataset_manifest_file=str(outputs[1]),
        baseline_file=str(outputs[2]),
        model_file=str(outputs[3]),
        walk_forward_file=str(outputs[4]),
        scenario_report_file=str(outputs[5]),
        research_state_file=str(tmp_path / "research_state.json"),
    )

    assert report.cached is True
    assert report.normalized_archives == 40
