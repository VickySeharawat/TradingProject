from __future__ import annotations

from typing import Any


def summarize_pnl_attribution(
    journal_rows: list[dict],
    position_rows: list[dict],
) -> dict[str, Any]:
    journal_by_id = {
        str(row["journal_id"]): row
        for row in journal_rows
        if row.get("journal_id")
    }
    closed = [
        row
        for row in position_rows
        if row.get("status") == "closed" and row.get("realized_pnl") is not None
    ]
    by_strategy: dict[str, dict[str, Any]] = {}
    by_agent: dict[str, dict[str, Any]] = {}
    by_regime: dict[str, dict[str, Any]] = {}
    by_pattern: dict[str, dict[str, Any]] = {}
    linked = 0

    ordered_closed = sorted(
        closed,
        key=lambda row: str(row.get("closed_at") or row.get("opened_at") or ""),
    )
    for position in ordered_closed:
        pnl = float(position["realized_pnl"])
        strategy = str(position.get("strategy") or "unknown")
        _record(by_strategy.setdefault(strategy, _empty_stats()), pnl)

        journal = journal_by_id.get(str(position.get("opened_from_journal_id") or ""))
        regime = _journal_regime(journal or {})
        direction = str(position.get("direction") or (journal or {}).get("direction") or "unknown")
        pattern_key = f"{strategy}|{direction}|{regime}"
        _record(by_pattern.setdefault(pattern_key, _empty_stats()), pnl)
        if journal is None:
            continue
        linked += 1
        _record(by_regime.setdefault(regime, _empty_stats()), pnl)
        for agent_name, opinion in journal.get("agent_consensus", {}).items():
            agent = by_agent.setdefault(
                str(agent_name),
                _empty_stats() | {"opinions": {}},
            )
            _record(agent, pnl)
            opinion_stats = agent["opinions"].setdefault(str(opinion), _empty_stats())
            _record(opinion_stats, pnl)

    total_pnl = sum(float(row["realized_pnl"]) for row in ordered_closed)
    return {
        "basis": "closed_positions_realized_pnl",
        "closed_trades": len(closed),
        "linked_trades": linked,
        "unlinked_trades": len(closed) - linked,
        "total_realized_pnl": round(total_pnl, 2),
        "learning": _learning_metrics(
            [float(row["realized_pnl"]) for row in ordered_closed]
        ),
        "session_memory": _session_memory(
            journal_by_id,
            position_rows,
        ),
        "by_strategy": _finalize_groups(by_strategy),
        "by_regime": _finalize_groups(by_regime),
        "historical_patterns": _historical_patterns(by_pattern),
        "by_agent": _finalize_groups(by_agent),
        "agent_attribution_note": (
            "Agent PnL is participation attribution and overlaps when multiple "
            "agents contributed to one trade."
        ),
    }


def _empty_stats() -> dict[str, Any]:
    return {
        "trades": 0,
        "wins": 0,
        "losses": 0,
        "breakeven": 0,
        "realized_pnl": 0.0,
        "gross_profit": 0.0,
        "gross_loss": 0.0,
        "_pnls": [],
    }


def _record(stats: dict[str, Any], pnl: float) -> None:
    stats["trades"] += 1
    stats["wins"] += pnl > 0
    stats["losses"] += pnl < 0
    stats["breakeven"] += pnl == 0
    stats["realized_pnl"] += pnl
    stats["gross_profit"] += max(pnl, 0.0)
    stats["gross_loss"] += abs(min(pnl, 0.0))
    stats["_pnls"].append(pnl)


def _finalize_groups(groups: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    finalized = {}
    for name, stats in sorted(groups.items()):
        row = dict(stats)
        row["realized_pnl"] = round(float(row["realized_pnl"]), 2)
        row["gross_profit"] = round(float(row["gross_profit"]), 2)
        row["gross_loss"] = round(float(row["gross_loss"]), 2)
        row["win_rate_pct"] = (
            round(row["wins"] / row["trades"] * 100, 2)
            if row["trades"]
            else None
        )
        row.update(_learning_metrics(row.pop("_pnls")))
        if "opinions" in row:
            row["opinions"] = _finalize_groups(row["opinions"])
        finalized[name] = row
    return finalized


def _learning_metrics(pnls: list[float], *, minimum_samples: int = 20) -> dict[str, Any]:
    gross_profit = sum(max(pnl, 0.0) for pnl in pnls)
    gross_loss = sum(abs(min(pnl, 0.0)) for pnl in pnls)
    profit_factor = (
        round(gross_profit / gross_loss, 3)
        if gross_loss
        else None
    )
    expectancy = round(sum(pnls) / len(pnls), 2) if pnls else None
    equity = 0.0
    peak = 0.0
    max_drawdown = 0.0
    loss_streak = 0
    max_loss_streak = 0
    for pnl in pnls:
        equity += pnl
        peak = max(peak, equity)
        max_drawdown = max(max_drawdown, peak - equity)
        loss_streak = loss_streak + 1 if pnl < 0 else 0
        max_loss_streak = max(max_loss_streak, loss_streak)

    if len(pnls) < minimum_samples:
        recommendation = "insufficient_sample"
    elif expectancy is not None and expectancy > 0 and (
        profit_factor is None or profit_factor >= 1.2
    ):
        recommendation = "promotion_candidate"
    elif expectancy is not None and (
        expectancy <= 0 or (profit_factor is not None and profit_factor < 0.8)
    ):
        recommendation = "demotion_candidate"
    else:
        recommendation = "continue_observation"
    return {
        "sample_size": len(pnls),
        "minimum_samples": minimum_samples,
        "expectancy": expectancy,
        "profit_factor": profit_factor,
        "max_drawdown": round(max_drawdown, 2),
        "max_consecutive_losses": max_loss_streak,
        "recommendation": recommendation,
        "influenced_decision": False,
    }


def _journal_regime(journal: dict) -> str:
    consensus = journal.get("agent_consensus", {})
    return str(
        consensus.get("market_regime_advisory_agent")
        or consensus.get("crypto_session_regime_advisory_agent")
        or "unknown"
    )


def _historical_patterns(
    groups: dict[str, dict[str, Any]],
    *,
    minimum_matches: int = 5,
) -> list[dict[str, Any]]:
    finalized = _finalize_groups(groups)
    patterns = []
    for key, stats in finalized.items():
        strategy, direction, regime = key.split("|", 2)
        patterns.append(
            {
                "strategy": strategy,
                "direction": direction,
                "regime": regime,
                **stats,
                "minimum_matches": minimum_matches,
                "analog_readiness": (
                    "usable_exact_match"
                    if stats["trades"] >= minimum_matches
                    else "insufficient_history"
                ),
                "influenced_decision": False,
            }
        )
    return sorted(
        patterns,
        key=lambda row: (-row["trades"], row["strategy"], row["direction"], row["regime"]),
    )


def _session_memory(
    journal_by_id: dict[str, dict],
    position_rows: list[dict],
    *,
    history_limit: int = 20,
) -> dict[str, Any]:
    active = []
    validated = []
    invalidated = []
    inconclusive = []
    ordered = sorted(
        position_rows,
        key=lambda row: str(row.get("closed_at") or row.get("opened_at") or ""),
    )
    for position in ordered:
        journal = journal_by_id.get(str(position.get("opened_from_journal_id") or ""), {})
        memory = {
            "position_id": position.get("position_id"),
            "symbol": position.get("symbol"),
            "strategy": position.get("strategy"),
            "direction": position.get("direction"),
            "regime": _journal_regime(journal),
            "exit_reason": position.get("exit_reason"),
            "realized_pnl": position.get("realized_pnl"),
            "agent_consensus": journal.get("agent_consensus", {}),
        }
        if position.get("status") == "open":
            active.append(memory)
        elif position.get("status") == "closed" and position.get("realized_pnl") is not None:
            pnl = float(position["realized_pnl"])
            (
                validated
                if pnl > 0
                else invalidated
                if pnl < 0
                else inconclusive
            ).append(memory)

    return {
        "active_assumptions": active[-history_limit:],
        "validated_assumptions": validated[-history_limit:],
        "invalidated_assumptions": invalidated[-history_limit:],
        "inconclusive_assumptions": inconclusive[-history_limit:],
        "active_count": len(active),
        "validated_count": len(validated),
        "invalidated_count": len(invalidated),
        "inconclusive_count": len(inconclusive),
        "history_limit": history_limit,
        "influenced_decision": False,
    }
