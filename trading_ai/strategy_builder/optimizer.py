from __future__ import annotations

from copy import deepcopy
from typing import Any, Iterable

from trading_ai.data_engine.indian_market_data import OhlcCandle
from trading_ai.strategy_builder.backtester import (
    frames_from_candles,
    frames_with_strategy_signals,
    run_backtest,
    run_walk_forward,
)
from trading_ai.strategy_builder.indicator_registry import IndicatorRegistry


BACKTEST_ASSUMPTIONS = {
    "fee_bps": 6.0,
    "slippage_bps": 3.0,
    "funding_bps": 1.0,
    "fill_mode": "next_open",
}


def optimization_rule_catalog(timeframe: str = "1h") -> list[dict[str, Any]]:
    """One auditable, non-duplicated parameterization of every OHLCV family."""
    return [
        _directional("ema", "ema_fast_slow", timeframe, {"fast": 9, "slow": 21}),
        _directional("supertrend", "supertrend", timeframe, {"atr_period": 10, "multiplier": 3}),
        _directional("macd", "macd", timeframe, {"fast": 12, "slow": 26, "signal": 9}),
        _directional("vwap", "vwap", timeframe, {"mode": "session"}),
        _directional("range_breakout", "range_breakout", timeframe, {"lookback": 20}),
        _directional("structure", "hh_ll_structure", timeframe, {"lookback": 6}),
        _directional("order_block_retest", "order_block_retest", timeframe, {"lookback": 12, "impulse_multiplier": 1.5}),
        _directional("order_block_invalidation", "order_block_invalidation", timeframe, {"lookback": 12, "impulse_multiplier": 1.5}),
        _directional("volume_spike", "volume_spike", timeframe, {"lookback": 20, "threshold": 1.5}),
        _numeric("rsi", "rsi", timeframe, "between", [20, 80], {"period": 14}),
        _numeric("atr", "atr", timeframe, "<=", 10_000, {"period": 14}),
        _numeric("relative_volume", "relative_volume", timeframe, ">=", 0.5, {"lookback": 20}),
        _numeric("bollinger", "bollinger_bands", timeframe, "between", [0.05, 0.95], {"period": 20, "deviation": 2}),
        _numeric("stochastic", "stochastic", timeframe, "between", [10, 90], {"period": 14}),
        _numeric("adx", "adx", timeframe, ">=", 20, {"period": 14}),
    ]


def indicator_coverage_audit() -> dict[str, list[str]]:
    catalog_ids = {row["indicator"] for row in optimization_rule_catalog()}
    definitions = IndicatorRegistry().definitions(implemented_only=True)
    return {
        "searched_from_candles": sorted(catalog_ids),
        "aliases_covered": sorted({"ema_9_21"}),
        "not_candle_backtestable": sorted(
            row["id"] for row in definitions
            if row["input_source"] in {"orderbook", "ticker"}
        ),
        "not_available_in_completed_candle_runtime": sorted(
            row["id"] for row in definitions
            if row["input_source"] == "ohlcv" and row["id"] not in catalog_ids and row["id"] != "ema_9_21"
        ),
    }


def optimize_strategy(
    candles: Iterable[OhlcCandle],
    *,
    symbol: str = "BTCUSD",
    timeframe: str = "1h",
    timeframes: tuple[str, ...] | None = None,
    warmup_frames: int = 200,
    final_holdout_fraction: float = 0.20,
) -> dict[str, Any]:
    """Test frozen research hypotheses, then open one winner's final holdout."""
    rows = list(candles)
    requested_timeframes = timeframes or (timeframe,)
    stops = (500, 750, 1_000, 1_500, 2_000)
    targets = (400, 500, 750, 1_000, 1_500, 2_000)
    tuned_results: list[dict[str, Any]] = []
    contexts: dict[str, dict[str, Any]] = {}
    structures_tested = 0
    for current_timeframe in requested_timeframes:
        catalog = _research_rule_catalog(current_timeframe)
        evidence_definition = _strategy_definition(
            "research_evidence", "Research Evidence", current_timeframe,
            [row["id"] for row in catalog], 50, [], 1_500, 1_500,
            catalog=catalog,
        )
        frames = frames_from_candles(evidence_definition, rows, symbol=symbol)[warmup_frames:]
        if len(frames) < 300:
            raise ValueError(f"{current_timeframe} optimization has fewer than 300 post-warmup frames.")
        final_size = max(1, int(len(frames) * final_holdout_fraction))
        development, final_holdout = frames[:-final_size], frames[-final_size:]
        validation_size = max(1, int(len(development) * 0.25))
        training, validation = development[:-validation_size], development[-validation_size:]
        contexts[current_timeframe] = {
            "development": development,
            "final_holdout": final_holdout,
            "training": training,
            "validation": validation,
            "frame_count": len(frames),
        }
        structures = _frozen_hypotheses()
        structures_tested += len(structures)
        for hypothesis, selected, filters in structures:
            signal_definition = _strategy_definition(
                "candidate", "Candidate", current_timeframe, selected, 100,
                filters, 1_500, 1_500, catalog=catalog,
            )
            signaled_training = frames_with_strategy_signals(signal_definition, training)
            signaled_validation = frames_with_strategy_signals(signal_definition, validation)
            for stop in stops:
                for target in targets:
                    definition = _strategy_definition(
                        "candidate", "Candidate", current_timeframe, selected, 100,
                        filters, stop, target, catalog=catalog,
                    )
                    result = _development_result(definition, signaled_training, signaled_validation)
                    result.update({"hypothesis": hypothesis, "timeframe": current_timeframe})
                    tuned_results.append(result)
    eligible = [row for row in tuned_results if _development_eligible(row)]
    ranked = eligible or tuned_results
    ranked.sort(key=_robust_rank, reverse=True)
    winner_result = ranked[0]
    winner = deepcopy(winner_result["definition"])
    winner.update({
        "id": "btcusd_research_selected_v1",
        "name": "BTCUSD Research-Selected Strategy v1",
        "status": "draft",
        "tags": ["research-selected", winner_result["hypothesis"], "completed-candles", "unpromoted"],
    })
    selected_timeframe = winner_result["timeframe"]
    selected_context = contexts[selected_timeframe]
    development = selected_context["development"]
    final_holdout = selected_context["final_holdout"]
    final_report = run_backtest(winner, final_holdout, **BACKTEST_ASSUMPTIONS)
    full_development = run_backtest(winner, development, **BACKTEST_ASSUMPTIONS)
    walk_forward = run_walk_forward(
        winner,
        development,
        window_size=max(20, len(development) // 8),
        **BACKTEST_ASSUMPTIONS,
    )
    stress = {
        "high_cost": run_backtest(winner, final_holdout, fee_bps=10, slippage_bps=8, funding_bps=3, fill_mode="next_open")["metrics"],
        "adverse_fill": run_backtest(winner, final_holdout, fee_bps=6, slippage_bps=3, funding_bps=1, fill_mode="worst")["metrics"],
    }
    final_metrics = final_report["metrics"]
    minimum_final_trades = 20 if selected_timeframe == "1h" else 12
    target_achieved = (
        final_metrics["total_trades"] >= minimum_final_trades
        and final_metrics["win_rate"] >= 70
        and final_metrics["expectancy"] > 0
        and (final_metrics["profit_factor"] or 0) >= 1.1
    )
    return {
        "strategy": winner,
        "indicator_coverage": indicator_coverage_audit(),
        "search": {
            "frozen_hypothesis_structures": structures_tested,
            "tuned_candidates": len(tuned_results),
            "eligible_candidates": len(eligible),
            "selection_used_final_holdout": False,
            "top_development_candidates": [_compact_result(row) for row in ranked[:10]],
        },
        "frame_split": {
            "timeframe": selected_timeframe,
            "warmup_excluded": warmup_frames,
            "training": len(selected_context["training"]),
            "validation": len(selected_context["validation"]),
            "final_holdout": len(final_holdout),
        },
        "selected_hypothesis": winner_result["hypothesis"],
        "training": winner_result["training"],
        "validation": winner_result["validation"],
        "development": full_development["metrics"],
        "walk_forward": {
            "stable": walk_forward["stable"],
            "segment_count": walk_forward["segment_count"],
            "profitable_segments": walk_forward["profitable_segments"],
        },
        "final_holdout": final_metrics,
        "stress": stress,
        "target": {
            "requested_win_rate": 70.0,
            "achieved_honestly": target_achieved,
            "minimum_final_trades": minimum_final_trades,
            "requires_positive_expectancy": True,
        },
    }


def _research_rule_catalog(timeframe: str) -> list[dict[str, Any]]:
    return [
        _directional("ema_9_21", "ema_fast_slow", timeframe, {"fast": 9, "slow": 21}),
        _directional("ema_20_50", "ema_fast_slow", timeframe, {"fast": 20, "slow": 50}),
        _directional("macd", "macd", timeframe, {"fast": 12, "slow": 26, "signal": 9}),
        _directional("range_breakout", "range_breakout", timeframe, {"lookback": 20}),
        _numeric("adx", "adx", timeframe, ">=", 20, {"period": 14}),
    ]


def _frozen_hypotheses() -> list[tuple[str, list[str], list[tuple[str, str, Any]]]]:
    result = []
    for ema in ("ema_9_21", "ema_20_50"):
        result.extend([
            ("h1_variable_ma", [ema], []),
            ("h2_filtered_ma", [ema], [("adx", ">=", 20)]),
            ("h3_confirmed_trend", [ema, "macd"], [("adx", ">=", 20)]),
            ("h4_breakout_trend", [ema, "range_breakout"], []),
        ])
    return result


def _development_result(definition: dict[str, Any], training: list[dict[str, Any]], validation: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "definition": definition,
        "training": run_backtest(definition, training, **BACKTEST_ASSUMPTIONS)["metrics"],
        "validation": run_backtest(definition, validation, **BACKTEST_ASSUMPTIONS)["metrics"],
    }


def _development_eligible(row: dict[str, Any]) -> bool:
    train, valid = row["training"], row["validation"]
    return (
        train["total_trades"] >= 30 and valid["total_trades"] >= 12
        and train["expectancy"] > 0 and valid["expectancy"] > 0
        and (train["profit_factor"] or 0) >= 1.05 and (valid["profit_factor"] or 0) >= 1.05
    )


def _signal_rank(row: dict[str, Any]) -> tuple[float, ...]:
    train, valid = row["training"], row["validation"]
    adequate = train["total_trades"] >= 30 and valid["total_trades"] >= 12
    return (
        float(adequate),
        min(train["expectancy"], valid["expectancy"]),
        min(train["profit_factor"] or 0, valid["profit_factor"] or 0),
        min(train["win_rate"], valid["win_rate"]),
    )


def _robust_rank(row: dict[str, Any]) -> tuple[float, ...]:
    train, valid = row["training"], row["validation"]
    return (
        min(train["profit_factor"] or 0, valid["profit_factor"] or 0),
        min(train["expectancy"], valid["expectancy"]),
        min(train["win_rate"], valid["win_rate"]),
        -max(train["max_drawdown"], valid["max_drawdown"]),
    )


def _compact_result(row: dict[str, Any]) -> dict[str, Any]:
    definition = row["definition"]
    return {
        "hypothesis": row.get("hypothesis"),
        "timeframe": row.get("timeframe"),
        "rules": [rule["id"] for rule in definition["condition_groups"][0]["rules"]],
        "minimum_score": definition["condition_groups"][0]["minimum_score"],
        "filters": [rule["id"] for group in definition["condition_groups"][1:] for rule in group.get("rules") or []],
        "stop_loss": definition["risk_policy"]["stop_loss"],
        "target": definition["risk_policy"]["target"],
        "training": row["training"],
        "validation": row["validation"],
    }


def _strategy_definition(
    strategy_id: str,
    name: str,
    timeframe: str,
    directional_ids: list[str],
    minimum_score: float,
    filters: list[tuple[str, str, Any]],
    stop: float,
    target: float,
    *,
    catalog: list[dict[str, Any]],
) -> dict[str, Any]:
    by_id = {row["id"]: row for row in catalog}
    entry_rules = [deepcopy(by_id[rule_id]) for rule_id in directional_ids]
    groups: list[dict[str, Any]] = [{
        "id": "entry_confirmation", "label": "Entry confirmation", "stage": "entry",
        "enabled": True, "operator": "WEIGHTED", "minimum_score": minimum_score,
        "rules": entry_rules,
    }]
    if filters:
        filter_rules = []
        for rule_id, operator, value in filters:
            rule = deepcopy(by_id[rule_id])
            rule.update({"operator": operator, "value": value})
            filter_rules.append(rule)
        groups.append({
            "id": "market_filters", "label": "Market filters", "stage": "filter",
            "enabled": True, "operator": "ALL", "minimum_score": 100,
            "rules": filter_rules,
        })
    return {
        "schema_version": "strategy_builder.v1",
        "id": strategy_id,
        "name": name,
        "market": "crypto",
        "status": "draft",
        "symbols": ["BTCUSD"],
        "tags": ["optimization"],
        "condition_groups": groups,
        "entry_action": {"enabled": True, "mode": "paper_market", "fallback": "skip", "timeout_candles": 1},
        "exit_action": {"name": "fixed_with_opposite_signal", "mode": "fixed", "timeframe": timeframe, "risk_reward_mode": "fixed"},
        "risk_policy": {
            "stop_loss": stop, "target": target, "max_open_positions": 1,
            "max_trades_per_day": 6, "max_daily_loss": stop * 3,
            "max_spread_pct": 0.2, "max_slippage_pct": 0.1,
            "max_stale_data_seconds": 90,
        },
        "execution": {"mode": "paper", "live_enabled": False},
    }


def _directional(rule_id: str, indicator: str, timeframe: str, params: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": rule_id, "type": "indicator_condition", "enabled": True,
        "required": False, "timeframe": timeframe, "indicator": indicator,
        "operator": "supports_direction", "weight": 100, "params": params,
    }


def _numeric(rule_id: str, indicator: str, timeframe: str, operator: str, value: Any, params: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": rule_id, "type": "indicator_condition", "enabled": True,
        "required": True, "timeframe": timeframe, "indicator": indicator,
        "operator": operator, "value": value, "weight": 100, "params": params,
    }
