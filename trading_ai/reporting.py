from __future__ import annotations

from dataclasses import asdict
from datetime import datetime
from enum import Enum
import json
from pathlib import Path
from typing import Any

from trading_ai.config import MarketDataConfig, MarketDataProviderName
from trading_ai.data_engine.advisory_performance import (
    JsonlAgentPerformanceLedgerStore,
    summarize_agent_performance,
)
from trading_ai.data_engine.providers import build_market_data_provider
from trading_ai.execution_engine.exit_rules import ExitRuleConfig, ExitRuleEngine
from trading_ai.execution_engine.journal import TradeJournal
from trading_ai.execution_engine.mark_to_market import MarkToMarketEngine
from trading_ai.execution_engine.position_report import summarize_positions
from trading_ai.execution_engine.positions import PaperPositionStore
from trading_ai.execution_engine.pnl_attribution import summarize_pnl_attribution
from trading_ai.execution_engine.report import summarize_journal
from trading_ai.execution_engine.risk_config_summary import RiskConfigSummary
from trading_ai.execution_engine.session_risk import summarize_session_risk
from trading_ai.strategy_profile import StrategyProfileStore


def build_react_dashboard_data(
    journal_file: str = "data/trade_journal.jsonl",
    positions_file: str = "data/paper_positions.json",
    reports_dir: str = "reports",
    stop_loss: float = 1000.0,
    target: float = 2000.0,
    session_risk_gate: bool = True,
    max_open_positions: int | None = None,
    max_positions_per_symbol: int | None = None,
    max_open_risk: float | None = None,
    provider: MarketDataProviderName = MarketDataProviderName.MOCK,
    replay_file: str | None = None,
    instrument_file: str | None = "data/zerodha_instruments.csv",
    api_key: str | None = None,
    access_token: str | None = None,
    base_url: str = "https://api.kite.trade",
    agent_performance_file: str | None = None,
    research_model_file: str | None = "data/history/models/nse_eod_linear_model.json",
    walk_forward_file: str | None = "data/history/reports/nse_eod_walk_forward.json",
    scenario_replay_file: str | None = "data/history/reports/nse_historical_scenario_replay.json",
    generated_at: datetime | None = None,
    strategy_profile: dict | None = None,
    strategy_profile_scores: dict | None = None,
    crypto_decision_report_file: str | None = "reports/crypto_real_decision_validation.json",
) -> dict[str, Any]:
    position_store = PaperPositionStore(positions_file)
    market_provider = build_market_data_provider(
        MarketDataConfig(
            provider=provider,
            replay_file=replay_file,
            instrument_file=instrument_file,
            api_key=api_key,
            access_token=access_token,
            base_url=base_url,
        )
    )
    journal_rows = TradeJournal(journal_file).read_all()
    journal_summary = summarize_journal(journal_rows)
    position_rows = position_store.read_all()
    position_summary = summarize_positions(position_rows)
    mtm_report = MarkToMarketEngine(market_provider).mark_positions(
        position_store.open_positions()
    )
    exit_report = ExitRuleEngine(
        ExitRuleConfig(stop_loss=stop_loss, target=target)
    ).evaluate(mtm_report)
    session_risk = summarize_session_risk(
        journal=journal_summary,
        positions=position_rows,
        mtm=mtm_report,
        stop_loss=stop_loss,
    )
    risk_config = RiskConfigSummary(
        stop_loss=stop_loss,
        target=target,
        session_risk_gate=session_risk_gate,
        max_open_positions=max_open_positions,
        max_positions_per_symbol=max_positions_per_symbol,
        max_open_risk=max_open_risk,
    )
    agent_performance = summarize_agent_performance(
        JsonlAgentPerformanceLedgerStore(agent_performance_file).read_all()
        if agent_performance_file
        else []
    )

    result: dict[str, Any] = {
        "generated_at": (generated_at or datetime.now()).isoformat(timespec="seconds"),
        "journal": asdict(journal_summary),
        "positions": asdict(position_summary),
        "paper_positions": position_rows,
        "mtm": asdict(mtm_report),
        "exits": asdict(exit_report),
        "session_risk": asdict(session_risk),
        "risk_config": asdict(risk_config),
        "agent_performance": agent_performance,
        "latest_decision": journal_rows[-1] if journal_rows else None,
        "latest_decision_agents": _latest_decision_agents(journal_rows),
        "research_health": _research_health(
            research_model_file,
            walk_forward_file,
            scenario_replay_file,
        ),
        "pnl_attribution": summarize_pnl_attribution(journal_rows, position_rows),
        "strategy_profile": strategy_profile or StrategyProfileStore().load(),
        "crypto_real_decision_report": _read_json(crypto_decision_report_file),
        "artifacts": list_report_artifacts(reports_dir),
    }

    if strategy_profile_scores is not None:
        result["strategy_profile_scores"] = strategy_profile_scores

    return result


def _latest_decision_agents(journal_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not journal_rows:
        return []
    latest = journal_rows[-1]
    consensus = latest.get("agent_consensus") or {}
    if not isinstance(consensus, dict):
        return []
    return [
        {
            "agent_name": agent_name,
            "opinion": str(opinion),
            **_agent_display_metadata(str(agent_name), str(opinion)),
            "symbol": latest.get("symbol"),
            "strategy": latest.get("strategy"),
            "status": latest.get("status"),
            "journal_id": latest.get("journal_id"),
            "timestamp": latest.get("timestamp"),
            "approved": bool(latest.get("approved")),
        }
        for agent_name, opinion in sorted(consensus.items())
    ]


def _agent_display_metadata(agent_name: str, opinion: str) -> dict[str, str]:
    name = agent_name.lower()
    value = opinion.lower()
    if any(term in name for term in ("risk", "confidence", "collaboration", "meta_strategy")):
        role = (
            "risk" if "risk" in name
            else "confidence" if "confidence" in name
            else "collaboration" if "collaboration" in name
            else "strategy"
        )
    elif any(term in name for term in ("regime", "volatility")):
        role = "regime"
    elif any(term in name for term in ("sentiment", "intermarket", "memory", "historical")):
        role = "context"
    elif any(term in name for term in ("liquidity", "support_resistance", "expiry", "greeks", "smart_money")):
        role = "confirmatory"
    else:
        role = "directional"

    if "trend" in name:
        family = "price_trend"
    elif any(term in name for term in ("candle", "fractal", "pattern")):
        family = "price_action"
    elif "volatility" in name:
        family = "volatility_regime"
    elif "regime" in name:
        family = "market_regime"
    elif any(term in name for term in ("microstructure", "depth")):
        family = "order_book"
    elif any(term in name for term in ("option", "greeks", "expiry", "smart_money")):
        family = "derivatives_positioning"
    elif any(term in name for term in ("liquidity", "support_resistance")):
        family = "location_liquidity"
    elif any(term in name for term in ("sector", "breadth")):
        family = "market_breadth"
    else:
        family = "context"

    bullish_terms = (
        "bullish",
        "bid_depth_dominant",
        "put_oi_building_faster",
        "put_oi_dominant",
        "price_above",
        "confirmed_swing_low",
        "lower_liquidity_sweep",
    )
    bearish_terms = (
        "bearish",
        "ask_depth_dominant",
        "call_oi_building_faster",
        "call_oi_dominant",
        "price_below",
        "confirmed_swing_high",
        "upper_liquidity_sweep",
    )
    direction = (
        "bullish"
        if any(term in value for term in bullish_terms)
        else "bearish"
        if any(term in value for term in bearish_terms)
        else "abstain"
        if value == "abstain" or "missing" in value or "unavailable" in value
        else "neutral"
    )
    return {"role": role, "evidence_family": family, "direction": direction}


def write_react_dashboard_data(data: dict[str, Any], output_file: str | Path) -> Path:
    output_path = Path(output_file)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(data, default=_json_default, indent=2) + "\n",
        encoding="utf-8",
    )
    return output_path


def list_report_artifacts(reports_dir: str | Path = "reports") -> list[dict[str, Any]]:
    root = Path(reports_dir)
    if not root.is_dir():
        return []

    artifacts = []
    for path in sorted(root.iterdir(), key=lambda item: item.stat().st_mtime, reverse=True):
        if not path.is_file():
            continue
        suffix = path.suffix.lower()
        if suffix not in {".html", ".json", ".txt"}:
            continue
        artifacts.append(
            {
                "name": path.name,
                "path": str(path.as_posix()),
                "type": _artifact_type(path),
                "modified_at": datetime.fromtimestamp(path.stat().st_mtime).isoformat(
                    timespec="seconds"
                ),
                "size_bytes": path.stat().st_size,
            }
        )
    return artifacts


def _artifact_type(path: Path) -> str:
    if path.name.startswith("daily_paper_run_"):
        return "daily_run"
    if path.suffix.lower() == ".html":
        return "dashboard"
    return path.suffix.lower().lstrip(".")


def _research_health(
    model_file: str | None,
    walk_forward_file: str | None,
    scenario_replay_file: str | None = None,
) -> dict[str, Any]:
    model = _read_json(model_file)
    walk = _read_json(walk_forward_file)
    scenario = _read_json(scenario_replay_file)
    folds = walk.get("folds", [])
    latest_accuracy = (
        folds[-1].get("accuracy", {}).get("model")
        if folds
        else None
    )
    prior_accuracies = [
        fold.get("accuracy", {}).get("model")
        for fold in folds[:-1]
        if fold.get("accuracy", {}).get("model") is not None
    ]
    prior_average = (
        sum(prior_accuracies) / len(prior_accuracies)
        if prior_accuracies
        else None
    )
    drift_delta = (
        round(latest_accuracy - prior_average, 4)
        if latest_accuracy is not None and prior_average is not None
        else None
    )
    return {
        "available": bool(model or walk),
        "status": model.get("status", "unavailable"),
        "promotion_gate_passed": bool(
            model.get("promotion_gate_passed")
            and walk.get("promotion_gate_passed")
        ),
        "decision_influence": False,
        "model_accuracy": model.get("accuracy", {}),
        "baseline_floor": model.get("baseline_floor", {}),
        "walk_forward": {
            "folds": len(folds),
            "overall": walk.get("overall", {}),
            "by_regime": walk.get("by_regime", {}),
        },
        "scenario_replay": scenario.get("summary", {}),
        "scenario_fidelity": scenario.get("data_fidelity", {}),
        "drift": {
            "latest_fold_accuracy": latest_accuracy,
            "prior_fold_average_accuracy": (
                round(prior_average, 4) if prior_average is not None else None
            ),
            "delta_pct_points": drift_delta,
            "status": (
                "degrading"
                if drift_delta is not None and drift_delta <= -5
                else "improving"
                if drift_delta is not None and drift_delta >= 5
                else "stable"
                if drift_delta is not None
                else "insufficient_folds"
            ),
        },
    }


def _read_json(file_path: str | None) -> dict[str, Any]:
    if not file_path:
        return {}
    path = Path(file_path)
    if not path.exists():
        return {}
    payload = json.loads(path.read_text(encoding="utf-8"))
    return payload if isinstance(payload, dict) else {}


def _json_default(value: Any) -> Any:
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)

