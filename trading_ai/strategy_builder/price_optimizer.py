from __future__ import annotations

from copy import deepcopy
from itertools import product
from typing import Any, Iterable

from trading_ai.data_engine.indian_market_data import OhlcCandle
from trading_ai.strategy_builder.backtester import (
    frames_from_candles,
    frames_with_strategy_signals,
    run_backtest,
    run_walk_forward,
)


ASSUMPTIONS = {"fee_bps": 6.0, "slippage_bps": 3.0, "funding_bps": 1.0, "fill_mode": "next_open"}


def optimize_price_strategy(
    candles: Iterable[OhlcCandle],
    *,
    symbol: str = "BTCUSD",
    timeframes: tuple[str, ...] = ("15m", "1h", "4h"),
    warmup_frames: int = 250,
    final_holdout_fraction: float = 0.20,
    finalists_per_timeframe: int = 4,
) -> dict[str, Any]:
    """Nested chronological search over price, entry, risk, and exit recipes."""
    rows = list(candles)
    contexts: dict[str, dict[str, Any]] = {}
    signal_rows: list[dict[str, Any]] = []
    entry_rows: list[dict[str, Any]] = []
    exit_rows: list[dict[str, Any]] = []

    for timeframe in timeframes:
        catalog = price_rule_catalog(timeframe)
        evidence_definition = _definition(
            timeframe, list(catalog), minimum_score=0, adx_threshold=None,
            entry=_entry_recipes()[0], risk=_baseline_risk(), exit_parameters={},
            catalog=catalog,
        )
        frames = frames_from_candles(evidence_definition, rows, symbol=symbol)[warmup_frames:]
        if len(frames) < 300:
            raise ValueError(f"{timeframe} has fewer than 300 post-warmup frames.")
        final_size = max(1, int(len(frames) * final_holdout_fraction))
        development, final_holdout = frames[:-final_size], frames[-final_size:]
        validation_size = max(1, int(len(development) * 0.25))
        training, validation = development[:-validation_size], development[-validation_size:]
        contexts[timeframe] = {
            "training": training,
            "validation": validation,
            "development": development,
            "final_holdout": final_holdout,
            "catalog": catalog,
        }

        timeframe_signals: list[dict[str, Any]] = []
        for primary, confirmation, adx_threshold, minimum_score in _signal_recipes(catalog):
            rule_ids = [primary] + ([confirmation] if confirmation else [])
            definition = _definition(
                timeframe, rule_ids, minimum_score=minimum_score, adx_threshold=adx_threshold,
                entry=_entry_recipes()[0], risk=_baseline_risk(), exit_parameters={}, catalog=catalog,
            )
            cached_training = frames_with_strategy_signals(definition, training)
            cached_validation = frames_with_strategy_signals(definition, validation)
            result = _result(definition, cached_training, cached_validation)
            result.update({
                "stage": "signal", "timeframe": timeframe, "primary": primary,
                "confirmation": confirmation, "adx_threshold": adx_threshold,
                "minimum_score": minimum_score,
                "cached_training": cached_training, "cached_validation": cached_validation,
            })
            timeframe_signals.append(result)
            signal_rows.append(_compact(result))
        timeframe_signals.sort(key=_rank, reverse=True)

        timeframe_entries: list[dict[str, Any]] = []
        for signal in timeframe_signals[:finalists_per_timeframe]:
            for entry in _entry_recipes():
                definition = deepcopy(signal["definition"])
                definition["entry_action"] = deepcopy(entry)
                result = _result(
                    definition,
                    signal["cached_training"],
                    signal["cached_validation"],
                )
                result.update({
                    "stage": "entry", "timeframe": timeframe,
                    "entry_recipe": entry, "signal": _compact(signal),
                    "cached_training": signal["cached_training"],
                    "cached_validation": signal["cached_validation"],
                })
                timeframe_entries.append(result)
                entry_rows.append(_compact(result))
        timeframe_entries.sort(key=_rank, reverse=True)

        for entry_result in timeframe_entries[:finalists_per_timeframe]:
            for risk, exit_parameters in _exit_recipes():
                definition = deepcopy(entry_result["definition"])
                definition["risk_policy"] = deepcopy(risk)
                definition["exit_action"] = {
                    "name": "dynamic_price_exit" if exit_parameters else "fixed",
                    "mode": "dynamic" if exit_parameters else "fixed",
                    "timeframe": timeframe,
                    "parameters": deepcopy(exit_parameters),
                }
                result = _result(
                    definition,
                    entry_result["cached_training"],
                    entry_result["cached_validation"],
                )
                result.update({"stage": "exit", "timeframe": timeframe})
                exit_rows.append(result)

    eligible = [row for row in exit_rows if _eligible(row)]
    ranked = eligible or exit_rows
    ranked.sort(key=_rank, reverse=True)
    selected = ranked[0]
    winner = deepcopy(selected["definition"])
    winner.update({
        "id": "btcusd_price_aware_research_v2",
        "name": "BTCUSD Price-Aware Research Strategy v2",
        "status": "draft",
        "tags": ["research-selected", "price-aware", "unpromoted", "paper-only"],
    })
    context = contexts[selected["timeframe"]]
    development_report = run_backtest(winner, context["development"], **ASSUMPTIONS)
    final_report = run_backtest(winner, context["final_holdout"], **ASSUMPTIONS)
    walk = run_walk_forward(
        winner,
        context["development"],
        window_size=max(20, len(context["development"]) // 8),
        **ASSUMPTIONS,
    )
    final_metrics = final_report["metrics"]
    achieved = (
        final_metrics["total_trades"] >= 30
        and final_metrics["win_rate"] >= 70
        and final_metrics["expectancy"] > 0
        and (final_metrics["profit_factor"] or 0) >= 1.1
    )
    return {
        "strategy": winner,
        "search": {
            "timeframes": list(timeframes),
            "signal_permutations": len(signal_rows),
            "entry_permutations": len(entry_rows),
            "exit_permutations": len(exit_rows),
            "eligible_exit_permutations": len(eligible),
            "selection_used_final_holdout": False,
            "top_signal_candidates": sorted(signal_rows, key=_compact_rank, reverse=True)[:10],
            "top_entry_candidates": sorted(entry_rows, key=_compact_rank, reverse=True)[:10],
            "top_exit_candidates": [_compact(row) for row in ranked[:20]],
            "unsupported_excluded": [
                "orderbook/ticker rules absent from historical OHLCV",
                "partial exits (not yet represented as one aggregate trade in the backtester)",
            ],
        },
        "frame_split": {
            "timeframe": selected["timeframe"],
            "warmup_excluded": warmup_frames,
            "training": len(context["training"]),
            "validation": len(context["validation"]),
            "final_holdout": len(context["final_holdout"]),
        },
        "training": selected["training"],
        "validation": selected["validation"],
        "development": development_report["metrics"],
        "walk_forward": {
            "stable": walk["stable"],
            "segment_count": walk["segment_count"],
            "profitable_segments": walk["profitable_segments"],
        },
        "final_holdout": final_metrics,
        "stress": {
            "high_cost": run_backtest(winner, context["final_holdout"], fee_bps=10, slippage_bps=8, funding_bps=3)["metrics"],
            "worst_fill": run_backtest(winner, context["final_holdout"], fee_bps=6, slippage_bps=3, funding_bps=1, fill_mode="worst")["metrics"],
        },
        "target": {
            "requested_win_rate": 70.0,
            "achieved_honestly": achieved,
            "minimum_final_trades": 30,
            "requires_positive_expectancy": True,
        },
    }


def price_rule_catalog(timeframe: str) -> dict[str, dict[str, Any]]:
    catalog = {
        "ema_9_21": _indicator("ema_9_21", "ema_fast_slow", timeframe, {"fast": 9, "slow": 21}),
        "ema_20_50": _indicator("ema_20_50", "ema_fast_slow", timeframe, {"fast": 20, "slow": 50}),
        "macd": _indicator("macd", "macd", timeframe, {"fast": 12, "slow": 26, "signal": 9}),
        "supertrend": _indicator("supertrend", "supertrend", timeframe, {"atr_period": 10, "multiplier": 3}),
        "range_breakout": _indicator("range_breakout", "range_breakout", timeframe, {"lookback": 20}),
        "adx": {
            **_indicator("adx", "adx", timeframe, {"period": 14}),
            "operator": ">=", "value": 20, "required": True,
        },
    }
    for reference, parameters in (
        ("ema20", {"type": "ema", "period": 20}),
        ("ema50", {"type": "ema", "period": 50}),
        ("ema200", {"type": "ema", "period": 200}),
        ("vwap", {"type": "vwap"}),
        ("range20", {"type": "rolling_range", "lookback": 20}),
        ("bollinger20", {"type": "bollinger", "period": 20, "deviation": 2}),
    ):
        for mode in ("trend", "reversion"):
            rule_id = f"price_{reference}_{mode}"
            catalog[rule_id] = {
                "id": rule_id, "type": "price_condition", "enabled": True,
                "required": False, "timeframe": timeframe, "source": "close",
                "reference": parameters, "direction_mode": mode,
                "normalization": "atr", "minimum_distance": 0.0,
                "atr_period": 14, "operator": "supports_direction", "weight": 100,
            }
    return catalog


def _signal_recipes(catalog: dict[str, dict[str, Any]]):
    primaries = [key for key in catalog if key != "adx"]
    # With equal-weight directional rules a 50 score and a 100 score make the
    # same decision: opposing directions leave the group neutral. Keep one
    # canonical threshold and avoid retesting mathematically identical rows.
    confirmations: list[str | None] = [None, "ema_9_21"]
    for primary, confirmation, adx, score in product(primaries, confirmations, (None, 20), (100,)):
        if confirmation == primary:
            continue
        yield primary, confirmation, adx, score


def _entry_recipes() -> list[dict[str, Any]]:
    result = [{"enabled": False, "mode": "market", "fallback": "skip", "timeout_candles": 1}]
    result.extend(
        {"enabled": True, "mode": f"{unit}_pullback", "max_pullback_value": value,
         "max_pullback_unit": unit, "fallback": "skip", "timeout_candles": 3}
        for unit, value in (("percent", 0.1), ("percent", 0.25), ("percent", 0.5), ("atr", 0.25), ("atr", 0.5))
    )
    return result


def _exit_recipes():
    stops = [("percent", value) for value in (0.5, 0.75, 1.0, 1.5)] + [("atr", value) for value in (1.0, 1.5, 2.0, 3.0)]
    targets = (0.75, 1.0, 1.25, 1.5, 2.0, 3.0)
    dynamics = (
        {},
        {"breakeven_after_r": 0.75},
        {"trailing_after_r": 1.0, "trailing_atr_multiplier": 2.0},
        {"breakeven_after_r": 0.75, "trailing_after_r": 1.0, "trailing_atr_multiplier": 2.0},
        {"time_stop_candles": 12},
    )
    for (stop_unit, stop), target, parameters in product(stops, targets, dynamics):
        yield {
            "stop_loss": stop, "stop_unit": stop_unit,
            "target": target, "target_unit": "r_multiple",
            "risk_per_trade_pct": 1.0, "lot_size": 0.001, "max_leverage": 2.0,
            "max_open_positions": 1, "max_spread_pct": 0.2,
            "max_slippage_pct": 0.1, "max_stale_data_seconds": 90,
        }, parameters


def _baseline_risk() -> dict[str, Any]:
    return {"stop_loss": 1.0, "stop_unit": "percent", "target": 1.0, "target_unit": "r_multiple"}


def _definition(timeframe, rule_ids, *, minimum_score, adx_threshold, entry, risk, exit_parameters, catalog):
    entry_rules = [deepcopy(catalog[rule_id]) for rule_id in rule_ids]
    groups = [{
        "id": "entry", "label": "Price-aware entry", "stage": "entry", "enabled": True,
        "operator": "WEIGHTED", "minimum_score": minimum_score, "rules": entry_rules,
    }]
    if adx_threshold is not None:
        adx = deepcopy(catalog["adx"])
        adx["value"] = adx_threshold
        groups.append({
            "id": "filter", "label": "Trend strength", "stage": "filter", "enabled": True,
            "operator": "ALL", "minimum_score": 100, "rules": [adx],
        })
    return {
        "schema_version": "strategy_builder.v1", "id": "candidate", "name": "Candidate",
        "market": "crypto", "status": "draft", "symbols": ["BTCUSD"], "tags": ["optimization"],
        "condition_groups": groups, "entry_action": deepcopy(entry),
        "exit_action": {"name": "fixed", "mode": "fixed", "timeframe": timeframe, "parameters": deepcopy(exit_parameters)},
        "risk_policy": deepcopy(risk), "execution": {"mode": "paper", "live_enabled": False},
    }


def _indicator(rule_id, indicator, timeframe, params):
    return {"id": rule_id, "type": "indicator_condition", "enabled": True, "required": False,
            "timeframe": timeframe, "indicator": indicator, "operator": "supports_direction", "weight": 100, "params": params}


def _result(definition, training, validation):
    return {"definition": definition,
            "training": run_backtest(definition, training, **ASSUMPTIONS)["metrics"],
            "validation": run_backtest(definition, validation, **ASSUMPTIONS)["metrics"]}


def _eligible(row):
    train, valid = row["training"], row["validation"]
    return (train["total_trades"] >= 40 and valid["total_trades"] >= 15
            and train["expectancy"] > 0 and valid["expectancy"] > 0
            and (train["profit_factor"] or 0) >= 1.05 and (valid["profit_factor"] or 0) >= 1.05)


def _rank(row):
    train, valid = row["training"], row["validation"]
    adequate = train["total_trades"] >= 40 and valid["total_trades"] >= 15
    return (float(adequate), min(train["profit_factor"] or 0, valid["profit_factor"] or 0),
            min(train["expectancy"], valid["expectancy"]), min(train["win_rate"], valid["win_rate"]),
            -max(train["max_drawdown_pct"], valid["max_drawdown_pct"]))


def _compact(row):
    definition = row["definition"]
    return {"timeframe": row.get("timeframe"),
            "rules": [rule["id"] for group in definition["condition_groups"] for rule in group["rules"]],
            "minimum_score": definition["condition_groups"][0]["minimum_score"],
            "entry_action": definition["entry_action"], "risk_policy": definition["risk_policy"],
            "exit_action": definition["exit_action"], "training": row["training"], "validation": row["validation"]}


def _compact_rank(row):
    return (min(row["training"]["profit_factor"] or 0, row["validation"]["profit_factor"] or 0),
            min(row["training"]["expectancy"], row["validation"]["expectancy"]))
