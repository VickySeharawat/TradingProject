from __future__ import annotations

from copy import deepcopy
from itertools import product
from typing import Any, Iterable

from trading_ai.data_engine.indian_market_data import OhlcCandle
from trading_ai.strategy_builder.backtester import (
    frames_from_candles,
    frames_with_strategy_signals,
    run_backtest,
)
from trading_ai.strategy_builder.historical_features import (
    HistoricalMetric,
    enrich_frames_with_delta_metrics,
)
from trading_ai.strategy_builder.price_optimizer import (
    ASSUMPTIONS,
    _baseline_risk,
    _definition,
    _entry_recipes,
    _exit_recipes,
    _signal_recipes,
    price_rule_catalog,
)


def optimize_robust_price_strategy(
    candles: Iterable[OhlcCandle],
    metrics: Iterable[HistoricalMetric],
    *,
    peer_candles: Iterable[OhlcCandle],
    symbol: str = "BTCUSD",
    timeframes: tuple[str, ...] = ("15m", "1h", "4h"),
    warmup_frames: int = 250,
    finalists_per_stage: int = 4,
    fold_count: int = 5,
) -> dict[str, Any]:
    """Search known development data using costed chronological robustness folds.

    This deliberately produces no "final holdout" claim: the prior holdout has
    already been inspected. Future forward data remains the next locked test.
    """
    candle_rows = list(candles)
    peer_rows = list(peer_candles)
    metric_rows = list(metrics)
    all_candidates: list[dict[str, Any]] = []
    search_counts = {"signal_filter": 0, "entry": 0, "exit": 0}

    for timeframe in timeframes:
        catalog = price_rule_catalog(timeframe)
        evidence_definition = _definition(
            timeframe, list(catalog), minimum_score=0, adx_threshold=None,
            entry=_entry_recipes()[0], risk=_baseline_risk(), exit_parameters={},
            catalog=catalog,
        )
        evidence_definition["condition_groups"].append({
            "id": "historical_metric_evidence", "label": "Historical metrics",
            "stage": "filter", "enabled": False, "operator": "ALL",
            "minimum_score": 100, "rules": _all_filter_rules(),
        })
        frames = frames_from_candles(
            evidence_definition, candle_rows, symbol=symbol,
        )[warmup_frames:]
        frames = enrich_frames_with_delta_metrics(
            evidence_definition,
            frames,
            metric_rows,
            symbol=symbol,
            peer_candles=peer_rows,
        )
        if len(frames) < fold_count * 50:
            raise ValueError(f"{timeframe} has insufficient post-warmup frames.")

        signal_results = []
        for primary, confirmation, adx_threshold, minimum_score in _signal_recipes(catalog):
            for filter_rules in _filter_recipes():
                definition = _definition(
                    timeframe,
                    [primary] + ([confirmation] if confirmation else []),
                    minimum_score=minimum_score,
                    adx_threshold=adx_threshold,
                    entry=_entry_recipes()[0],
                    risk=_baseline_risk(),
                    exit_parameters={},
                    catalog=catalog,
                )
                _append_filter_group(definition, filter_rules)
                cached = frames_with_strategy_signals(definition, frames)
                result = _evaluate(definition, cached, fold_count=fold_count)
                result.update({"timeframe": timeframe, "cached": cached})
                signal_results.append(result)
                search_counts["signal_filter"] += 1
                if len(signal_results) > finalists_per_stage:
                    signal_results.sort(key=_rank, reverse=True)
                    del signal_results[finalists_per_stage:]
        signal_results.sort(key=_rank, reverse=True)

        entry_results = []
        for signal in signal_results[:finalists_per_stage]:
            for entry in _entry_recipes():
                definition = deepcopy(signal["definition"])
                definition["entry_action"] = deepcopy(entry)
                result = _evaluate(definition, signal["cached"], fold_count=fold_count)
                result.update({"timeframe": timeframe, "cached": signal["cached"]})
                entry_results.append(result)
                search_counts["entry"] += 1
                if len(entry_results) > finalists_per_stage:
                    entry_results.sort(key=_rank, reverse=True)
                    del entry_results[finalists_per_stage:]
        entry_results.sort(key=_rank, reverse=True)

        for entry in entry_results[:finalists_per_stage]:
            for risk, parameters, legs in _robust_exit_recipes():
                definition = deepcopy(entry["definition"])
                definition["risk_policy"] = deepcopy(risk)
                definition["exit_action"] = {
                    "name": "partial_dynamic" if legs else "dynamic_price_exit",
                    "mode": "dynamic" if parameters or legs else "fixed",
                    "timeframe": timeframe,
                    "parameters": deepcopy(parameters),
                    "legs": deepcopy(legs),
                }
                result = _evaluate(definition, entry["cached"], fold_count=fold_count)
                result.update({"timeframe": timeframe})
                all_candidates.append(result)
                search_counts["exit"] += 1

    eligible = [row for row in all_candidates if row["eligible"]]
    ranked = eligible or all_candidates
    ranked.sort(key=_rank, reverse=True)
    selected = ranked[0]
    winner = deepcopy(selected["definition"])
    winner.update({
        "id": "btcusd_robust_carry_research_v3",
        "name": "BTCUSD Robust Price + Carry Research v3",
        "status": "draft",
        "tags": ["research-selected", "price-aware", "carry-aware", "paper-only", "unpromoted"],
        "execution": {"mode": "paper", "live_enabled": False},
    })
    return {
        "strategy": winner,
        "selection": _compact(selected),
        "search": {
            **search_counts,
            "timeframes": list(timeframes),
            "eligible_candidates": len(eligible),
            "known_data_only": True,
            "untouched_final_holdout_available": False,
            "top_candidates": [_compact(row) for row in ranked[:20]],
            "excluded_from_365d_search": [
                "order-book depth and aggressive trade flow: no official historical archive",
                "future observations reserved for the next locked forward test",
            ],
        },
        "gates": {
            "profit_factor": 1.15,
            "max_drawdown_pct": 10.0,
            "profitable_fold_fraction": 0.70,
            "minimum_trades": 60,
            "minimum_trades_per_fold": 8,
        },
    }


def _evaluate(
    definition: dict[str, Any],
    frames: list[dict[str, Any]],
    *,
    fold_count: int,
) -> dict[str, Any]:
    report = run_backtest(definition, frames, **ASSUMPTIONS)
    fold_size = len(frames) // fold_count
    folds = [
        run_backtest(
            definition,
            frames[index * fold_size : (index + 1) * fold_size if index < fold_count - 1 else len(frames)],
            **ASSUMPTIONS,
        )["metrics"]
        for index in range(fold_count)
    ]
    metrics = report["metrics"]
    profitable_fraction = sum(row["net_return_pct"] > 0 for row in folds) / len(folds)
    minimum_fold_trades = min(int(row["total_trades"]) for row in folds)
    profit_factor = metrics["profit_factor"] or 0.0
    eligible = (
        metrics["total_trades"] >= 60
        and metrics["net_return_pct"] > 0
        and profit_factor >= 1.15
        and metrics["max_drawdown_pct"] <= 10.0
        and profitable_fraction >= 0.70
        and minimum_fold_trades >= 8
    )
    return {
        "definition": definition,
        "metrics": metrics,
        "folds": folds,
        "profitable_fold_fraction": profitable_fraction,
        "minimum_fold_trades": minimum_fold_trades,
        "eligible": eligible,
    }


def _rank(row: dict[str, Any]) -> tuple[float, ...]:
    metrics = row["metrics"]
    drawdown = max(float(metrics["max_drawdown_pct"]), 0.25)
    fold_returns = [float(fold["net_return_pct"]) for fold in row["folds"]]
    robust_return = min(fold_returns) if fold_returns else float("-inf")
    return (
        float(row["eligible"]),
        float(row["profitable_fold_fraction"]),
        float(row["minimum_fold_trades"] >= 8),
        robust_return,
        float(metrics["net_return_pct"]) / drawdown,
        float(metrics["profit_factor"] or 0.0),
        float(metrics["net_return_pct"]),
        -float(metrics["max_drawdown_pct"]),
    )


def _filter_recipes() -> list[list[dict[str, Any]]]:
    funding = [_market_rule("funding_normal", "funding_rate_abs", "<=", value) for value in (0.03, 0.05, 0.10)]
    oi = _market_rule("positive_oi_change", "open_interest_change", ">", 0.0)
    correlations = [_market_rule("btc_eth_correlation", "btc_eth_correlation", ">=", value) for value in (0.3, 0.6)]
    return [
        [],
        *[[rule] for rule in funding],
        [oi],
        *[[rule] for rule in correlations],
        *[[deepcopy(funding[index]), deepcopy(oi)] for index in (0, 1)],
        *[[deepcopy(funding[1]), deepcopy(oi), deepcopy(correlation)] for correlation in correlations],
    ]


def _all_filter_rules() -> list[dict[str, Any]]:
    rules: dict[str, dict[str, Any]] = {}
    for recipe in _filter_recipes():
        for rule in recipe:
            rules[str(rule["id"])] = rule
    return list(rules.values())


def _append_filter_group(definition: dict[str, Any], rules: list[dict[str, Any]]) -> None:
    if rules:
        definition["condition_groups"].append({
            "id": "historical_filters", "label": "Carry and cross-market filters",
            "stage": "filter", "enabled": True, "operator": "ALL",
            "minimum_score": 100, "rules": deepcopy(rules),
        })


def _market_rule(rule_id: str, metric: str, operator: str, value: float) -> dict[str, Any]:
    return {
        "id": rule_id, "type": "market_condition", "enabled": True,
        "required": True, "metric": metric, "operator": operator,
        "value": value, "weight": 100,
    }


def _robust_exit_recipes():
    yield from ((risk, parameters, []) for risk, parameters in _exit_recipes())
    stops = [("percent", value) for value in (0.5, 0.75, 1.0, 1.5)] + [
        ("atr", value) for value in (1.0, 1.5, 2.0, 3.0)
    ]
    partials = (
        ({}, [{"type": "take_profit", "qty_pct": 50, "r": 1}, {"type": "take_profit", "qty_pct": 50, "r": 2}]),
        ({}, [{"type": "take_profit", "qty_pct": 33, "r": 1}, {"type": "take_profit", "qty_pct": 33, "r": 2}, {"type": "take_profit", "qty_pct": 34, "r": 3}]),
        ({"breakeven_after_r": 1.0, "trailing_after_r": 1.0, "trailing_atr_multiplier": 2.0}, [{"type": "take_profit", "qty_pct": 50, "r": 1}]),
    )
    for (stop_unit, stop), (parameters, legs) in product(stops, partials):
        yield {
            "stop_loss": stop, "stop_unit": stop_unit,
            "target": 0.0, "target_unit": "r_multiple",
            "risk_per_trade_pct": 1.0, "lot_size": 0.001, "max_leverage": 2.0,
            "max_open_positions": 1, "max_spread_pct": 0.2,
            "max_slippage_pct": 0.1, "max_stale_data_seconds": 90,
        }, parameters, legs


def _compact(row: dict[str, Any]) -> dict[str, Any]:
    definition = row["definition"]
    return {
        "timeframe": row.get("timeframe"),
        "rules": [rule["id"] for group in definition["condition_groups"] for rule in group.get("rules") or []],
        "entry_action": definition["entry_action"],
        "risk_policy": definition["risk_policy"],
        "exit_action": definition["exit_action"],
        "metrics": row["metrics"],
        "folds": row["folds"],
        "profitable_fold_fraction": row["profitable_fold_fraction"],
        "minimum_fold_trades": row["minimum_fold_trades"],
        "eligible": row["eligible"],
    }
