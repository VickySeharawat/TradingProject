from __future__ import annotations

from copy import deepcopy
from datetime import timedelta
from typing import Any, Iterable

from trading_ai.data_engine.indian_market_data import OhlcCandle
from trading_ai.strategy_builder.backtester import (
    chronological_split,
    frames_from_candles,
    run_backtest,
    run_walk_forward,
)
from trading_ai.strategy_builder.promotion_gate import evaluate_promotion_gate


def candle_integrity_report(
    candles: Iterable[OhlcCandle],
    *,
    symbol: str,
    expected_interval_seconds: int = 60,
) -> dict[str, Any]:
    rows = sorted(
        (row for row in candles if row.symbol == symbol),
        key=lambda row: row.interval_start,
    )
    if not rows:
        return {
            "symbol": symbol,
            "rows": 0,
            "passed": False,
            "reason": "No candles are available for the requested symbol.",
        }
    unique_keys = {
        (row.interval_start, row.interval_seconds)
        for row in rows
    }
    duplicates = len(rows) - len(unique_keys)
    invalid_ohlc = sum(
        1
        for row in rows
        if row.high < max(row.open, row.close, row.low)
        or row.low > min(row.open, row.close, row.high)
    )
    wrong_interval = sum(1 for row in rows if row.interval_seconds != expected_interval_seconds)
    gaps = []
    for previous, current in zip(rows, rows[1:]):
        seconds = int((current.interval_start - previous.interval_start).total_seconds())
        if seconds != expected_interval_seconds:
            gaps.append(seconds)
    expected_rows = int(
        (rows[-1].interval_start - rows[0].interval_start).total_seconds()
        // expected_interval_seconds
    ) + 1
    completeness = len(unique_keys) / expected_rows if expected_rows > 0 else 0.0
    return {
        "symbol": symbol,
        "rows": len(rows),
        "unique_rows": len(unique_keys),
        "first": rows[0].interval_start.isoformat(),
        "last": rows[-1].interval_start.isoformat(),
        "duration_days": round(
            (rows[-1].interval_start - rows[0].interval_start).total_seconds() / 86_400,
            4,
        ),
        "expected_rows_between_first_last": expected_rows,
        "completeness": round(completeness, 6),
        "duplicates": duplicates,
        "invalid_ohlc": invalid_ohlc,
        "wrong_interval": wrong_interval,
        "gap_count": len(gaps),
        "largest_gap_seconds": max(gaps, default=0),
        "zero_volume_rows": sum(1 for row in rows if row.volume_delta == 0),
        "passed": (
            duplicates == 0
            and invalid_ohlc == 0
            and wrong_interval == 0
            and completeness >= 0.995
        ),
    }


def run_research_protocol(
    strategy: dict[str, Any],
    candles: Iterable[OhlcCandle],
    *,
    symbol: str,
    fee_bps: float = 6.0,
    slippage_bps: float = 3.0,
    funding_bps: float = 1.0,
    fill_mode: str = "next_open",
    warmup_frames: int = 200,
    out_of_sample_fraction: float = 0.25,
    walk_forward_segments: int = 8,
) -> dict[str, Any]:
    rows = list(candles)
    integrity = candle_integrity_report(rows, symbol=symbol)
    frames = frames_from_candles(strategy, rows, symbol=symbol)
    evaluated_frames = frames[warmup_frames:]
    if len(evaluated_frames) < 8:
        raise ValueError("Research backtest has too few post-warmup evidence frames.")
    training, out_of_sample = chronological_split(
        evaluated_frames,
        out_of_sample_fraction=out_of_sample_fraction,
    )
    common = {
        "fee_bps": fee_bps,
        "slippage_bps": slippage_bps,
        "funding_bps": funding_bps,
        "fill_mode": fill_mode,
    }
    historical = run_backtest(strategy, training, **common)
    oos = run_backtest(strategy, out_of_sample, **common)
    walk_forward = run_walk_forward(
        strategy,
        evaluated_frames,
        window_size=max(2, len(evaluated_frames) // max(1, walk_forward_segments)),
        **common,
    )
    promotion = evaluate_promotion_gate(
        historical,
        oos,
        walk_forward,
        thresholds={"max_drawdown": 15_000},
    )
    net_trades = [float(row["net_pnl"]) for row in oos.get("trades") or []]
    positive_total = sum(value for value in net_trades if value > 0)
    largest_winner_share = (
        max((value for value in net_trades if value > 0), default=0.0) / positive_total
        if positive_total > 0
        else None
    )
    return {
        "strategy_id": strategy["id"],
        "symbol": symbol,
        "integrity": integrity,
        "frame_count": len(frames),
        "warmup_frames_excluded": min(warmup_frames, len(frames)),
        "evaluated_frame_count": len(evaluated_frames),
        "historical": historical,
        "out_of_sample": oos,
        "walk_forward": walk_forward,
        "promotion_gate": promotion,
        "research_checks": {
            "integrity_passed": integrity.get("passed", False),
            "oos_minimum_30_trades": oos["metrics"]["total_trades"] >= 30,
            "oos_positive_expectancy": oos["metrics"]["expectancy"] > 0,
            "oos_profit_factor_1_2": (oos["metrics"]["profit_factor"] or 0) >= 1.2,
            "oos_max_drawdown_10r": oos["metrics"]["max_drawdown"] <= 15_000,
            "walk_forward_stable": walk_forward["stable"],
            "largest_winner_below_25pct": (
                largest_winner_share is not None and largest_winner_share <= 0.25
            ),
        },
        "largest_oos_winner_share": (
            round(largest_winner_share, 6)
            if largest_winner_share is not None
            else None
        ),
    }


def run_declared_stress_cases(
    strategy: dict[str, Any],
    candles: Iterable[OhlcCandle],
    *,
    symbol: str,
    warmup_frames: int = 200,
) -> dict[str, Any]:
    rows = list(candles)
    cases = {
        "primary": (strategy, 6.0, 3.0, 1.0, "next_open"),
        "high_cost": (strategy, 10.0, 8.0, 3.0, "next_open"),
        "adverse_fill": (strategy, 6.0, 3.0, 1.0, "worst"),
        "risk_sensitivity_low": (_with_risk(strategy, 1_000, 2_000), 6.0, 3.0, 1.0, "next_open"),
        "risk_sensitivity_high": (_with_risk(strategy, 2_000, 4_000), 6.0, 3.0, 1.0, "next_open"),
    }
    reports = {}
    for name, (definition, fee, slippage, funding, fill) in cases.items():
        report = run_research_protocol(
            definition,
            rows,
            symbol=symbol,
            fee_bps=fee,
            slippage_bps=slippage,
            funding_bps=funding,
            fill_mode=fill,
            warmup_frames=warmup_frames,
        )
        reports[name] = {
            "assumptions": report["historical"]["assumptions"],
            "historical": report["historical"]["metrics"],
            "out_of_sample": report["out_of_sample"]["metrics"],
            "walk_forward_stable": report["walk_forward"]["stable"],
            "research_checks": report["research_checks"],
        }
    return reports


def candles_for_first_days(
    candles: Iterable[OhlcCandle],
    *,
    symbol: str,
    days: int,
) -> list[OhlcCandle]:
    rows = sorted(
        (row for row in candles if row.symbol == symbol),
        key=lambda row: row.interval_start,
    )
    if not rows:
        return []
    end = rows[0].interval_start + timedelta(days=days)
    return [row for row in rows if row.interval_start < end]


def _with_risk(strategy: dict[str, Any], stop_loss: float, target: float) -> dict[str, Any]:
    definition = deepcopy(strategy)
    definition["risk_policy"] = {
        **(definition.get("risk_policy") or {}),
        "stop_loss": stop_loss,
        "target": target,
    }
    return definition
