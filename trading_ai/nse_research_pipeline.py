from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import json
from pathlib import Path

from trading_ai.eod_baseline_evaluation import evaluate_eod_baselines
from trading_ai.eod_linear_model import train_eod_linear_model
from trading_ai.eod_training_dataset import build_eod_training_dataset
from trading_ai.eod_walk_forward import evaluate_eod_walk_forward
from trading_ai.historical_scenario_replay import replay_historical_scenarios
from trading_ai.nse_udiff_normalizer import normalize_nse_udiff_reports


@dataclass(frozen=True)
class NseResearchPipelineReport:
    cached: bool
    normalized_archives: int
    labeled_rows: int | None
    walk_forward_rows: int | None
    model_promoted: bool | None


def refresh_nse_research_pipeline(
    *,
    raw_root: str = "data/history/raw/indian/nse_daily",
    equity_candle_file: str = "data/history/normalized/nse_equity_eod_candles.jsonl",
    derivative_file: str = "data/history/normalized/nse_derivative_eod.jsonl",
    option_chain_file: str = "data/history/normalized/nse_index_option_chains.jsonl",
    normalization_state_file: str = "data/history/manifests/nse_udiff_normalization_state.json",
    dataset_file: str = "data/history/datasets/nse_eod_training_rows.jsonl",
    dataset_manifest_file: str = "data/history/manifests/nse_eod_training_dataset.json",
    baseline_file: str = "data/history/reports/nse_eod_baselines.json",
    model_file: str = "data/history/models/nse_eod_linear_model.json",
    walk_forward_file: str = "data/history/reports/nse_eod_walk_forward.json",
    scenario_report_file: str = "data/history/reports/nse_historical_scenario_replay.json",
    research_state_file: str = "data/history/manifests/nse_research_pipeline_state.json",
) -> NseResearchPipelineReport:
    normalization = normalize_nse_udiff_reports(
        raw_root=raw_root,
        equity_candle_file=equity_candle_file,
        derivative_file=derivative_file,
        option_chain_file=option_chain_file,
        state_file=normalization_state_file,
    )
    signature = _normalization_signature(normalization_state_file)
    outputs = (
        dataset_file,
        dataset_manifest_file,
        baseline_file,
        model_file,
        walk_forward_file,
        scenario_report_file,
    )
    if normalization.cached and _research_is_current(
        research_state_file=research_state_file,
        signature=signature,
        outputs=outputs,
        normalization_state_file=normalization_state_file,
    ):
        return NseResearchPipelineReport(
            cached=True,
            normalized_archives=normalization.archives,
            labeled_rows=None,
            walk_forward_rows=None,
            model_promoted=None,
        )
    dataset = build_eod_training_dataset(
        equity_candle_file=equity_candle_file,
        option_chain_file=option_chain_file,
        output_file=dataset_file,
        manifest_file=dataset_manifest_file,
    )
    evaluate_eod_baselines(dataset_file=dataset_file, report_file=baseline_file)
    model = train_eod_linear_model(
        dataset_file=dataset_file,
        baseline_report_file=baseline_file,
        model_file=model_file,
    )
    walk_forward = evaluate_eod_walk_forward(
        dataset_file=dataset_file,
        report_file=walk_forward_file,
    )
    replay_historical_scenarios(
        option_chain_file=option_chain_file,
        training_dataset_file=dataset_file,
        report_file=scenario_report_file,
    )
    _write_research_state(research_state_file, signature)
    return NseResearchPipelineReport(
        cached=False,
        normalized_archives=normalization.archives,
        labeled_rows=dataset.labeled_rows,
        walk_forward_rows=walk_forward.scored_rows,
        model_promoted=model.promoted and walk_forward.promotion_gate_passed,
    )


def _normalization_signature(file_path: str) -> str:
    payload = Path(file_path).read_bytes()
    return hashlib.sha256(payload).hexdigest()


def _research_is_current(
    *,
    research_state_file: str,
    signature: str,
    outputs: tuple[str, ...],
    normalization_state_file: str,
) -> bool:
    output_paths = [Path(path) for path in outputs]
    if not all(path.exists() for path in output_paths):
        return False
    state_path = Path(research_state_file)
    if state_path.exists():
        state = json.loads(state_path.read_text(encoding="utf-8"))
        return state.get("normalization_signature") == signature
    normalization_mtime = Path(normalization_state_file).stat().st_mtime_ns
    if min(path.stat().st_mtime_ns for path in output_paths) < normalization_mtime:
        return False
    _write_research_state(research_state_file, signature)
    return True


def _write_research_state(file_path: str, signature: str) -> None:
    path = Path(file_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"normalization_signature": signature}, indent=2),
        encoding="utf-8",
    )
