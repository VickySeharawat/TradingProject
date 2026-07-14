from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
from typing import Any

from trading_ai.crypto_decision_audit import run_crypto_decision_audit


def run_crypto_real_decision_validation(
    *,
    journal_file: str = "data/delta_trade_journal.jsonl",
    candle_file: str = "data/delta_crypto_mark_candles.jsonl",
    intelligence_file: str = "data/delta_intelligence_observations.jsonl",
    profile_file: str = "data/strategy_profiles.json",
    builder_file: str | None = None,
    symbols: tuple[str, ...] = ("BTCUSD", "ETHUSD"),
    limit: int = 6,
) -> dict[str, Any]:
    rows = _latest_journal_rows(journal_file, symbols=symbols, limit=limit)
    decisions = []
    for row in rows:
        audit = run_crypto_decision_audit(
            symbol=str(row["symbol"]),
            candle_file=candle_file,
            intelligence_file=intelligence_file,
            profile_file=profile_file,
            builder_file=builder_file,
            as_of=str(row["timestamp"]),
            reference_values={},
        )
        decisions.append(_decision_validation(row, audit))
    return {
        "generated_at": datetime.now().isoformat(),
        "inputs": {
            "journal_file": journal_file,
            "candle_file": candle_file,
            "intelligence_file": intelligence_file,
            "profile_file": profile_file,
            "builder_file": builder_file,
            "symbols": list(symbols),
            "limit": limit,
        },
        "summary": _summary(decisions),
        "decisions": decisions,
    }


def write_crypto_real_decision_validation_report(
    report: dict[str, Any],
    *,
    json_file: str = "reports/crypto_real_decision_validation.json",
    markdown_file: str = "reports/crypto_real_decision_validation.md",
) -> None:
    json_path = Path(json_file)
    md_path = Path(markdown_file)
    json_path.parent.mkdir(parents=True, exist_ok=True)
    md_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
    md_path.write_text(render_crypto_real_decision_validation_markdown(report), encoding="utf-8")


def render_crypto_real_decision_validation_markdown(report: dict[str, Any]) -> str:
    summary = report["summary"]
    rows = [
        "# Crypto Real Decision Validation Report",
        "",
        f"- Generated at: `{report['generated_at']}`",
        f"- Journal file: `{report['inputs']['journal_file']}`",
        f"- Decisions checked: `{summary['decisions_checked']}`",
        f"- Validation status: `{summary['status']}`",
        "",
        "## Summary",
        "",
        "| Metric | Value |",
        "|---|---:|",
        f"| Decisions checked | {summary['decisions_checked']} |",
        f"| Actual rejected | {summary['actual_rejected']} |",
        f"| Actual accepted | {summary['actual_accepted']} |",
        f"| Direction mismatches | {summary['direction_mismatches']} |",
        f"| Strategy mismatches | {summary['strategy_mismatches']} |",
        f"| Gate mismatches | {summary['gate_mismatches']} |",
        f"| Strategy evidence rows | {summary.get('strategy_evidence_rows', 0)} |",
        "",
        "## Decision Checks",
        "",
        "| Journal | Time | Symbol | Actual | Recomputed | Direction OK | Strategy OK | Gate OK |",
        "|---|---|---|---|---|---:|---:|---:|",
    ]
    for decision in report["decisions"]:
        rows.append(
            "| {journal_id} | {timestamp} | {symbol} | {actual_direction}/{actual_status} | "
            "{recomputed_direction}/{recomputed_order_status} | {direction_ok} | "
            "{strategy_ok} | {gate_ok} |".format(**decision)
        )
    for decision in report["decisions"]:
        rows.extend(_render_decision_detail(decision))
    rows.append("")
    return "\n".join(rows)


def _render_decision_detail(decision: dict[str, Any]) -> list[str]:
    rows = [
        "",
        f"## {decision['journal_id']} `{decision['symbol']}`",
        "",
        "### Actual Vs Recomputed",
        "",
        "| Field | Actual Journal | Recomputed Audit | Match |",
        "|---|---|---|---:|",
        f"| Direction | {decision['actual_direction']} | {decision['recomputed_direction']} | {decision['direction_ok']} |",
        f"| Strategy | {decision['actual_strategy']} | {decision['recomputed_strategy']} | {decision['strategy_ok']} |",
        f"| Order created | {decision['actual_order_created']} | {decision['recomputed_order_created']} | {decision['gate_ok']} |",
        f"| Confidence | {decision['actual_confidence']} | {decision['recomputed_confidence']} | n/a |",
        "",
        "### Rejection Reasons",
        "",
        "**Actual journal:**",
        "",
    ]
    rows.extend(f"- {item}" for item in decision["actual_rejected_reasons"] or ["None"])
    rows.extend(["", "**Recomputed audit:**", ""])
    rows.extend(f"- {item}" for item in decision["recomputed_rejected_reasons"] or ["None"])
    rows.extend(
        [
            "",
            "### Strategy Profile Indicators",
            "",
            f"- Profile: `{decision['profile_name']}`",
            f"- Trend score: `{decision['profile_score']}`",
            f"- Direction: `{decision['profile_direction']}`",
            f"- Passed: `{decision['profile_passed']}`",
            f"- Builder enabled: `{decision.get('builder_enabled')}`",
            f"- Builder decision: `{decision.get('builder_decision')}`",
            f"- Builder direction: `{decision.get('builder_direction')}`",
            f"- Builder passed: `{decision.get('builder_passed')}`",
            "",
            "| Timeframe | Indicator | Direction | Score | Available | Reason |",
            "|---|---|---:|---:|---:|---|",
        ]
    )
    for item in decision["indicator_rows"]:
        rows.append(
            "| {timeframe} | {indicator} | {direction} | {score} | {available} | {reason} |".format(
                **item
            )
        )
    if decision.get("builder_groups"):
        rows.extend(
            [
                "",
                "### Strategy Builder Preview",
                "",
                "| Group | Direction | Score | Passed | Required Passed |",
                "|---|---|---:|---:|---:|",
            ]
        )
        for group in decision.get("builder_groups") or []:
            rows.append(
                f"| {group.get('label') or group.get('id')} | {group.get('direction')} | {group.get('score')} | {group.get('passed')} | {group.get('required_passed')} |"
            )
        rows.extend(["", "**Builder reasons:**", ""])
        rows.extend(f"- {item}" for item in decision.get("builder_reasons") or ["None"])
    rows.extend(
        [
        ]
    )
    rows.extend(
        [
            "",
            "### Data And Timeframe Checks",
            "",
            "| Timeframe | VWAP Available | Direction | Price vs VWAP pct |",
            "|---|---:|---|---:|",
        ]
    )
    for timeframe, item in decision["timeframe_framework"].items():
        rows.append(
            f"| {timeframe} | {item['vwap_available']} | {item['direction']} | {item['price_vs_vwap_pct']} |"
        )
    rows.extend(["", "### Findings", ""])
    rows.extend(f"- {item}" for item in decision["findings"])
    return rows


def _latest_journal_rows(
    journal_file: str,
    *,
    symbols: tuple[str, ...],
    limit: int,
) -> list[dict[str, Any]]:
    path = Path(journal_file)
    if not path.exists():
        return []
    selected = []
    allowed = {symbol.upper() for symbol in symbols}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if str(row.get("symbol", "")).upper() not in allowed:
            continue
        selected.append(row)
    return selected[-limit:]


def _decision_validation(row: dict[str, Any], audit: dict[str, Any]) -> dict[str, Any]:
    paper = audit["paper_signal"]
    evidence = row.get("decision_evidence") if isinstance(row.get("decision_evidence"), dict) else {}
    recorded_strategy = evidence.get("strategy") if isinstance(evidence.get("strategy"), dict) else {}
    recorded_profile_score = recorded_strategy.get("profile_score") if isinstance(recorded_strategy.get("profile_score"), dict) else {}
    profile_score = recorded_profile_score or audit["strategy_profile"]["score"]
    replay_builder = audit.get("strategy_builder") or {}
    replay_builder_preview = replay_builder.get("preview") or {}
    actual_order_created = bool(row.get("approved") and row.get("legs"))
    recomputed_order_created = bool(paper["would_create_order"])
    actual_reasons = list(row.get("rejected_reasons") or [])
    recomputed_reasons = list(paper.get("rejected_reasons") or [])
    actual_position_limit_block = any(
        "Position limit active" in reason for reason in actual_reasons
    )
    gate_ok = (
        actual_order_created == recomputed_order_created
        or (actual_position_limit_block and recomputed_order_created)
    )
    indicator_rows = (
        recorded_strategy.get("indicator_rows")
        or _builder_indicator_rows(replay_builder_preview)
        or profile_score.get("indicators")
        or []
    )
    validation_status = (
        "EVIDENCE_GAP" if not evidence
        else "CONFIG_DRIFT" if row.get("direction") != paper["direction"] or row.get("strategy") != paper["strategy"]
        else "PASS"
    )
    return {
        "journal_id": row.get("journal_id"),
        "timestamp": row.get("timestamp"),
        "symbol": row.get("symbol"),
        "actual_status": row.get("status"),
        "actual_direction": row.get("direction"),
        "actual_strategy": row.get("strategy"),
        "actual_confidence": row.get("confidence"),
        "actual_order_created": actual_order_created,
        "actual_rejected_reasons": actual_reasons,
        "actual_position_limit_block": actual_position_limit_block,
        "recomputed_order_status": "CREATED" if recomputed_order_created else "REJECTED",
        "recomputed_direction": paper["direction"],
        "recomputed_strategy": paper["strategy"],
        "recomputed_confidence": paper["confidence"],
        "recomputed_order_created": recomputed_order_created,
        "recomputed_rejected_reasons": recomputed_reasons,
        "direction_ok": row.get("direction") == paper["direction"],
        "strategy_ok": row.get("strategy") == paper["strategy"],
        "gate_ok": gate_ok,
        "validation_status": validation_status,
        "evidence_schema_version": evidence.get("schema_version"),
        "profile_name": recorded_strategy.get("name") or audit["strategy_profile"]["name"],
        "strategy_fingerprint": recorded_strategy.get("fingerprint"),
        "evidence_source_timestamp": (evidence.get("market_data") or {}).get("source_timestamp"),
        "profile_score": profile_score["score"],
        "profile_direction": profile_score["direction"],
        "profile_passed": profile_score["passed"],
        "indicator_rows": indicator_rows,
        "builder_enabled": replay_builder.get("enabled", False),
        "builder_decision": replay_builder_preview.get("decision"),
        "builder_direction": replay_builder_preview.get("direction"),
        "builder_passed": replay_builder_preview.get("passed"),
        "builder_reasons": replay_builder_preview.get("reasons") or [],
        "builder_groups": replay_builder_preview.get("groups") or [],
        "recorded_builder_preview": recorded_strategy.get("builder_preview"),
        "recorded": evidence or None,
        "replay_current_config": {
            "direction": paper["direction"],
            "strategy": paper["strategy"],
            "confidence": paper["confidence"],
            "would_create_order": paper["would_create_order"],
        },
        "drift": {
            "classification": validation_status,
            "configuration_comparison_available": bool(evidence),
        },
        "timeframe_framework": audit["timeframe_framework"],
        "findings": _decision_findings(row, audit, gate_ok),
    }


def _builder_indicator_rows(preview: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for group in preview.get("groups") or []:
        for item in group.get("rules") or []:
            actual = item.get("actual") if isinstance(item.get("actual"), dict) else {}
            rows.append({
                "rule_id": item.get("rule_id"),
                "timeframe": actual.get("timeframe"),
                "indicator": actual.get("indicator"),
                "status": "ok" if item.get("available") else "missing_data",
                "available": item.get("available"),
                "passed": item.get("passed"),
                "direction": item.get("direction"),
                "score": actual.get("score"),
                "reason": item.get("reason"),
            })
    return rows


def _decision_findings(
    row: dict[str, Any],
    audit: dict[str, Any],
    gate_ok: bool,
) -> list[str]:
    findings = []
    if not gate_ok:
        findings.append(
            "Actual journal order gate differs from recomputed audit. Check whether code or configuration changed after the journal row."
        )
    unavailable_vwap = [
        timeframe
        for timeframe, item in audit["timeframe_framework"].items()
        if not item["vwap_available"]
        and any(
            indicator["indicator"] == "vwap" and indicator["timeframe"] == timeframe
            for indicator in audit["strategy_profile"]["score"]["indicators"]
        )
    ]
    if unavailable_vwap:
        findings.append(
            "VWAP unavailable for timeframe(s): "
            + ", ".join(unavailable_vwap)
            + ". Related VWAP rules should abstain or fail validation."
        )
    if any("Position limit active" in reason for reason in row.get("rejected_reasons", [])):
        findings.append("Actual signal passed but position-risk limits blocked a new paper position.")
    if not findings:
        findings.append("Actual journal decision matches the recomputed audit gates.")
    return findings


def _summary(decisions: list[dict[str, Any]]) -> dict[str, Any]:
    direction_mismatches = sum(not item["direction_ok"] for item in decisions)
    strategy_mismatches = sum(not item["strategy_ok"] for item in decisions)
    gate_mismatches = sum(not item["gate_ok"] for item in decisions)
    evidence_gaps = sum(item.get("validation_status") == "EVIDENCE_GAP" for item in decisions)
    config_drifts = sum(item.get("validation_status") == "CONFIG_DRIFT" for item in decisions)
    return {
        "status": "evidence_gap" if evidence_gaps else "config_drift" if config_drifts else "pass" if not (direction_mismatches or strategy_mismatches or gate_mismatches) else "review",
        "decisions_checked": len(decisions),
        "actual_rejected": sum(item["actual_status"] == "REJECTED" for item in decisions),
        "actual_accepted": sum(
            item["actual_order_created"] for item in decisions
        ),
        "direction_mismatches": direction_mismatches,
        "strategy_mismatches": strategy_mismatches,
        "gate_mismatches": gate_mismatches,
        "evidence_gaps": evidence_gaps,
        "configuration_drifts": config_drifts,
        "strategy_evidence_rows": sum(len(item.get("indicator_rows") or []) for item in decisions),
    }
