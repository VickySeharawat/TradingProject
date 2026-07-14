from __future__ import annotations

from dataclasses import asdict, dataclass
import math
from typing import Any, Iterable

from trading_ai.strategy_builder.rule_engine import preview_strategy
from trading_ai.data_engine.feature_engine import FeatureEngine
from trading_ai.data_engine.indian_market_data import OhlcCandle
from trading_ai.strategy_builder.indicator_engine import IndicatorEngine
from trading_ai.models import MarketContext
from trading_ai.strategy_builder.indicator_registry import IndicatorRegistry
from trading_ai.strategy_builder.dynamic_indicators import evaluate_candle_indicator, resample_completed
from trading_ai.strategy_builder.price_conditions import evaluate_price_condition


FILL_MODES = {"next_open", "mid", "best", "worst", "spread_adjusted"}


@dataclass(frozen=True)
class BacktestTrade:
    direction: str
    entry_time: str
    exit_time: str
    entry_price: float
    exit_price: float
    gross_pnl: float
    fees: float
    funding_cost: float
    net_pnl: float
    exit_reason: str
    quantity: float
    initial_risk: float
    r_multiple: float
    return_pct: float
    partial_exits: int


def run_backtest(
    definition: dict[str, Any],
    frames: Iterable[dict[str, Any]],
    *,
    fee_bps: float = 5.0,
    slippage_bps: float = 2.0,
    funding_bps: float = 0.0,
    fill_mode: str = "next_open",
    initial_capital: float = 100_000.0,
) -> dict[str, Any]:
    """Run deterministic next-frame execution over point-in-time evidence."""
    if fill_mode not in FILL_MODES:
        raise ValueError(f"Unsupported fill_mode: {fill_mode}")
    rows = list(frames)
    # Validate once per run. Large research grids may evaluate the same frozen
    # definition across thousands of frames; repeating schema validation on
    # every frame changes no result and dominates runtime.
    preview_strategy(definition, rule_values={})
    trades: list[BacktestTrade] = []
    position: dict[str, Any] | None = None
    pending: dict[str, Any] | None = None
    account_equity = float(initial_capital)

    for frame in rows:
        price = float(frame["price"])
        open_price = float(frame.get("open", price))
        timestamp = str(frame["timestamp"])
        if pending and pending.get("action") == "reverse" and position is not None:
            trade = _close_trade(position, open_price, timestamp, "opposite_signal", fee_bps, slippage_bps, funding_bps)
            trades.append(trade)
            account_equity += trade.net_pnl
            position = None
        if pending and position is None:
            direction = pending["direction"]
            entry_price, remains_pending = _pending_entry_fill(
                pending,
                frame,
                slippage_bps=slippage_bps,
                fill_mode=fill_mode,
            )
            if entry_price is not None:
                position = _open_position(
                    definition,
                    direction=direction,
                    entry_time=timestamp,
                    entry_price=entry_price,
                    frame=frame,
                    account_equity=account_equity,
                )
                pending = None
            elif not remains_pending:
                pending = None

        if position is not None:
            _apply_frame_funding(position, frame)
            reason, exit_price = _intrabar_exit(
                position,
                frame,
                definition.get("exit_action") or {},
            )
            if reason:
                trade = _close_trade(position, exit_price, timestamp, reason, fee_bps, slippage_bps, funding_bps)
                trades.append(trade)
                account_equity += trade.net_pnl
                position = None
            elif _apply_partial_exits(
                position,
                frame,
                fee_bps=fee_bps,
                slippage_bps=slippage_bps,
            ):
                trade = _close_trade(
                    position,
                    float(position["last_partial_price"]),
                    timestamp,
                    "partial_targets",
                    fee_bps,
                    slippage_bps,
                    funding_bps,
                )
                trades.append(trade)
                account_equity += trade.net_pnl
                position = None

        if frame.get("_strategy_signal_evaluated"):
            direction = frame.get("_strategy_direction")
        else:
            preview = preview_strategy(
                definition,
                rule_values=frame.get("rule_values") or {},
                _validated=True,
            )
            if not preview["passed"]:
                continue
            direction = preview["direction"]
        if direction not in {"bullish", "bearish"}:
            continue
        if position is None and pending is None:
            pending = _make_pending_entry(definition, frame, direction=direction, action="enter")
        elif position is not None and position["direction"] != direction:
            pending = _make_pending_entry(definition, frame, direction=direction, action="reverse")

    if position is not None and rows:
        trade = _close_trade(
                position,
                float(rows[-1]["price"]),
                str(rows[-1]["timestamp"]),
                "end_of_test",
                fee_bps,
                slippage_bps,
                funding_bps,
            )
        trades.append(trade)
        account_equity += trade.net_pnl
    return _report(
        definition,
        rows,
        trades,
        fee_bps,
        slippage_bps,
        funding_bps,
        fill_mode,
        initial_capital=initial_capital,
    )


def frames_with_strategy_signals(
    definition: dict[str, Any],
    frames: Iterable[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Cache entry decisions when only risk exits vary across a search grid."""
    preview_strategy(definition, rule_values={})
    result = []
    for frame in frames:
        preview = preview_strategy(
            definition,
            rule_values=frame.get("rule_values") or {},
            _validated=True,
        )
        result.append({
            **frame,
            "_strategy_signal_evaluated": True,
            "_strategy_direction": preview["direction"] if preview["passed"] else None,
        })
    return result


def frames_from_candles(
    definition: dict[str, Any],
    candles: Iterable[OhlcCandle],
    *,
    symbol: str,
) -> list[dict[str, Any]]:
    """Generate point-in-time rule evidence from completed candles only."""
    selected = sorted(
        (row for row in candles if row.symbol == symbol),
        key=lambda row: row.interval_start,
    )
    rules = list(_definition_rules(_definition_groups(definition)))
    candle_rules = [rule for rule in rules if rule.get("type") in {"indicator_condition", "price_condition"}]
    timeframes = {str(rule.get("timeframe") or "1m") for rule in candle_rules}
    if candle_rules and len(timeframes) == 1:
        return _frames_from_single_timeframe(
            definition,
            selected,
            candle_rules,
            timeframe=next(iter(timeframes)),
        )
    engine = FeatureEngine(candle_interval_seconds=60)
    indicator_engine = IndicatorEngine()
    registry = IndicatorRegistry()
    frames: list[dict[str, Any]] = []
    for index, candle in enumerate(selected):
        features = engine.build(MarketContext(snapshot=candle.to_snapshot()))
        evidence: dict[str, dict[str, Any]] = {}
        timeframe_cache: dict[str, list[OhlcCandle]] = {}
        for rule in rules:
            if rule.get("type") not in {"indicator_condition", "price_condition"}:
                continue
            timeframe = str(rule.get("timeframe") or "1m")
            timeframe_candles = timeframe_cache.setdefault(
                timeframe,
                resample_completed(selected[: index + 1], timeframe),
            )
            dynamic = (
                evaluate_price_condition(rule, timeframe_candles)
                if rule.get("type") == "price_condition"
                else indicator_engine.evaluate_rule(rule, timeframe_candles)
            )
            evidence[str(rule["id"])] = (
                {**dynamic, "timeframe": timeframe}
                if dynamic is not None
                else registry.evaluate(
                    str(rule.get("indicator") or ""),
                    timeframe=timeframe,
                    features=features,
                )
            )
        timestamp = candle.interval_start.isoformat()
        frames.append(
            {
                "timestamp": timestamp,
                "price": candle.close,
                "open": candle.open,
                "high": candle.high,
                "low": candle.low,
                "close": candle.close,
                "atr": _frame_atr(timeframe_cache.setdefault(
                    str((definition.get("exit_action") or {}).get("timeframe") or "1m"),
                    resample_completed(selected[: index + 1], str((definition.get("exit_action") or {}).get("timeframe") or "1m")),
                ), definition),
                "rule_values": evidence,
            }
        )
    return frames


def _frames_from_single_timeframe(
    definition: dict[str, Any],
    selected: list[OhlcCandle],
    rules: list[dict[str, Any]],
    *,
    timeframe: str,
    history_window: int = 1_000,
) -> list[dict[str, Any]]:
    """Evaluate homogeneous-timeframe strategies without repeated full resampling.

    A bounded 1,000-candle history is long enough to eliminate EMA seeding
    effects for the currently supported Strategy Builder periods while keeping
    multi-month research runs practical. Each frame still contains evidence
    available only through that completed candle, and execution remains on the
    following frame in ``run_backtest``.
    """
    decision_candles = resample_completed(selected, timeframe)
    feature_engine = FeatureEngine(candle_interval_seconds=decision_candles[0].interval_seconds if decision_candles else 60)
    indicator_engine = IndicatorEngine()
    registry = IndicatorRegistry()
    frames: list[dict[str, Any]] = []
    for index, candle in enumerate(decision_candles):
        history = decision_candles[max(0, index + 1 - history_window) : index + 1]
        features = feature_engine.build(MarketContext(snapshot=candle.to_snapshot()))
        evidence: dict[str, dict[str, Any]] = {}
        for rule in rules:
            dynamic = (
                evaluate_price_condition(rule, history)
                if rule.get("type") == "price_condition"
                else indicator_engine.evaluate_rule(rule, history)
            )
            evidence[str(rule["id"])] = (
                {**dynamic, "timeframe": timeframe}
                if dynamic is not None
                else registry.evaluate(
                    str(rule.get("indicator") or ""),
                    timeframe=timeframe,
                    features=features,
                )
            )
        frames.append({
            "timestamp": candle.interval_start.isoformat(),
            "price": candle.close,
            "open": candle.open,
            "high": candle.high,
            "low": candle.low,
            "close": candle.close,
            "atr": _frame_atr(history, definition),
            "rule_values": evidence,
        })
    return frames


def run_candle_backtest(
    definition: dict[str, Any],
    candles: Iterable[OhlcCandle],
    *,
    symbol: str,
    fee_bps: float = 5.0,
    slippage_bps: float = 2.0,
    funding_bps: float = 0.0,
    fill_mode: str = "next_open",
) -> dict[str, Any]:
    frames = frames_from_candles(
        definition,
        candles,
        symbol=symbol,
    )
    report = run_backtest(definition, frames, fee_bps=fee_bps, slippage_bps=slippage_bps, funding_bps=funding_bps, fill_mode=fill_mode)
    report["source"] = {"type": "completed_delta_candles", "symbol": symbol}
    return report


def chronological_split(
    frames: Iterable[dict[str, Any]],
    *,
    out_of_sample_fraction: float = 0.25,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    rows = list(frames)
    if not 0 < out_of_sample_fraction < 1:
        raise ValueError("out_of_sample_fraction must be between 0 and 1.")
    split = max(1, min(len(rows), int(len(rows) * (1.0 - out_of_sample_fraction))))
    return rows[:split], rows[split:]


def run_walk_forward(
    definition: dict[str, Any],
    frames: Iterable[dict[str, Any]],
    *,
    window_size: int,
    fee_bps: float = 5.0,
    slippage_bps: float = 2.0,
    funding_bps: float = 0.0,
    fill_mode: str = "next_open",
) -> dict[str, Any]:
    rows = list(frames)
    if window_size < 2:
        raise ValueError("window_size must be at least 2.")
    segments = [
        run_backtest(
            definition,
            rows[start : start + window_size],
            fee_bps=fee_bps,
            slippage_bps=slippage_bps,
            funding_bps=funding_bps,
            fill_mode=fill_mode,
        )
        for start in range(0, len(rows), window_size)
        if len(rows[start : start + window_size]) >= 2
    ]
    return {
        "segments": segments,
        "segment_count": len(segments),
        "profitable_segments": sum(1 for row in segments if row["metrics"]["net_pnl"] > 0),
        "stable": bool(segments) and sum(1 for row in segments if row["metrics"]["net_pnl"] > 0) / len(segments) >= 0.6,
    }


def _slipped(price: float, direction: str, bps: float, *, entering: bool) -> float:
    sign = 1.0 if direction == "bullish" else -1.0
    if not entering:
        sign *= -1.0
    return price * (1.0 + sign * bps / 10_000.0)


def _entry_fill_price(frame: dict[str, Any], direction: str, slippage_bps: float, fill_mode: str) -> float:
    price = float(frame["price"])
    open_price = float(frame.get("open", price))
    high = float(frame.get("high", max(open_price, price)))
    low = float(frame.get("low", min(open_price, price)))
    close = float(frame.get("close", price))
    if fill_mode == "mid":
        raw = (open_price + close) / 2.0
        effective_slippage = slippage_bps
    elif fill_mode == "best":
        raw = low if direction == "bullish" else high
        effective_slippage = slippage_bps
    elif fill_mode == "worst":
        raw = high if direction == "bullish" else low
        effective_slippage = slippage_bps
    elif fill_mode == "spread_adjusted":
        raw = open_price
        spread_pct = float(frame.get("spread_pct", 0.0) or 0.0)
        effective_slippage = slippage_bps + spread_pct * 50.0
    else:
        raw = open_price
        effective_slippage = slippage_bps
    return _slipped(raw, direction, effective_slippage, entering=True)


def _make_pending_entry(
    definition: dict[str, Any],
    frame: dict[str, Any],
    *,
    direction: str,
    action: str,
) -> dict[str, Any]:
    entry = definition.get("entry_action") or {}
    enabled = bool(entry.get("enabled", False))
    mode = str(entry.get("mode") or "market") if enabled else "market"
    signal_price = float(frame.get("close", frame["price"]))
    unit = str(entry.get("pullback_unit") or entry.get("max_pullback_unit") or "percent")
    value = float(entry.get("pullback_value") or entry.get("max_pullback_value") or 0.0)
    distance = _risk_distance(
        value,
        unit,
        signal_price,
        atr_value=float(frame.get("atr") or 0.0),
    ) if value > 0 else 0.0
    sign = 1.0 if direction == "bullish" else -1.0
    uses_pullback = enabled and (
        "pullback" in mode
        or mode in {"limit", "limit_at_liquidity"}
    ) and distance > 0
    return {
        "action": action,
        "direction": direction,
        "mode": mode if uses_pullback else "market",
        "limit_price": signal_price - sign * distance if uses_pullback else None,
        "age": 0,
        "timeout_candles": max(1, int(entry.get("timeout_candles") or 1)),
        "fallback": str(entry.get("fallback") or "skip"),
    }


def _pending_entry_fill(
    pending: dict[str, Any],
    frame: dict[str, Any],
    *,
    slippage_bps: float,
    fill_mode: str,
) -> tuple[float | None, bool]:
    direction = str(pending["direction"])
    if pending.get("mode") == "market":
        return _entry_fill_price(frame, direction, slippage_bps, fill_mode), False
    high = float(frame.get("high", frame["price"]))
    low = float(frame.get("low", frame["price"]))
    limit_price = float(pending["limit_price"])
    if low <= limit_price <= high:
        return _slipped(limit_price, direction, slippage_bps, entering=True), False
    pending["age"] = int(pending.get("age") or 0) + 1
    if pending["age"] < int(pending["timeout_candles"]):
        return None, True
    if pending.get("fallback") in {"market", "market_on_timeout", "next_open"}:
        return _entry_fill_price(frame, direction, slippage_bps, fill_mode), False
    return None, False


def _intrabar_exit(
    position: dict[str, Any],
    frame: dict[str, Any],
    exit_action: dict[str, Any],
) -> tuple[str | None, float]:
    high = float(frame.get("high", frame["price"]))
    low = float(frame.get("low", frame["price"]))
    position["bars_held"] = int(position.get("bars_held") or 0) + 1
    position["highest_price"] = max(float(position.get("highest_price") or high), high)
    position["lowest_price"] = min(float(position.get("lowest_price") or low), low)
    stop = float(position.get("stop_price") or 0.0)
    target = float(position.get("target_price") or 0.0)
    if position["direction"] == "bullish":
        if stop > 0 and low <= stop:
            return _stop_reason(position), stop
        if target > 0 and high >= target:
            return "target", target
    else:
        if stop > 0 and high >= stop:
            return _stop_reason(position), stop
        if target > 0 and low <= target:
            return "target", target
    parameters = exit_action.get("parameters") or exit_action
    time_stop = int(parameters.get("time_stop_candles") or 0)
    if time_stop > 0 and position["bars_held"] >= time_stop:
        return "time_stop", float(frame.get("close", frame["price"]))
    # A newly activated stop is available from the next candle. This avoids
    # assuming the unknown intrabar ordering between the favorable excursion
    # that activated it and a retracement through the new stop.
    _update_dynamic_stop(position, frame, parameters)
    return None, float(frame["price"])


def _update_dynamic_stop(
    position: dict[str, Any],
    frame: dict[str, Any],
    parameters: dict[str, Any],
) -> None:
    initial_distance = float(position.get("stop_distance") or 0.0)
    if initial_distance <= 0:
        return
    direction = position["direction"]
    entry = float(position["entry_price"])
    sign = 1.0 if direction == "bullish" else -1.0
    favorable = (
        float(position["highest_price"]) - entry
        if direction == "bullish"
        else entry - float(position["lowest_price"])
    )
    favorable_r = favorable / initial_distance

    breakeven_after_r = float(parameters.get("breakeven_after_r") or 0.0)
    if breakeven_after_r > 0 and favorable_r >= breakeven_after_r:
        offset_r = float(parameters.get("breakeven_offset_r") or 0.0)
        candidate = entry + sign * initial_distance * offset_r
        current = float(position.get("stop_price") or 0.0)
        position["stop_price"] = max(current, candidate) if direction == "bullish" else min(current, candidate)
        position["breakeven_activated"] = True

    trailing_after_r = float(parameters.get("trailing_after_r") or 0.0)
    trailing_atr = float(parameters.get("trailing_atr_multiplier") or 0.0)
    atr = float(frame.get("atr") or position.get("entry_atr") or 0.0)
    if trailing_after_r > 0 and trailing_atr > 0 and atr > 0 and favorable_r >= trailing_after_r:
        extreme = float(position["highest_price"] if direction == "bullish" else position["lowest_price"])
        candidate = extreme - sign * atr * trailing_atr
        current = float(position.get("stop_price") or 0.0)
        position["stop_price"] = max(current, candidate) if direction == "bullish" else min(current, candidate)
        position["trailing_activated"] = True


def _stop_reason(position: dict[str, Any]) -> str:
    if position.get("trailing_activated"):
        return "trailing_stop"
    if position.get("breakeven_activated"):
        return "breakeven_stop"
    return "stop"


def _open_position(
    definition: dict[str, Any],
    *,
    direction: str,
    entry_time: str,
    entry_price: float,
    frame: dict[str, Any],
    account_equity: float,
) -> dict[str, Any]:
    risk = definition.get("risk_policy") or {}
    stop_value = float(risk.get("stop_loss") or 0.0)
    target_value = float(risk.get("target") or 0.0)
    stop_unit = str(risk.get("stop_unit") or risk.get("stop_loss_unit") or "points")
    target_unit = str(risk.get("target_unit") or "points")
    atr_value = float(frame.get("atr") or 0.0)
    stop_distance = _risk_distance(stop_value, stop_unit, entry_price, atr_value=atr_value)
    target_distance = _risk_distance(
        target_value,
        target_unit,
        entry_price,
        atr_value=atr_value,
        initial_stop_distance=stop_distance,
    )
    quantity = _position_quantity(
        risk,
        account_equity=account_equity,
        entry_price=entry_price,
        stop_distance=stop_distance,
    )
    sign = 1.0 if direction == "bullish" else -1.0
    return {
        "direction": direction,
        "entry_time": entry_time,
        "entry_price": entry_price,
        "entry_atr": atr_value,
        "stop_distance": stop_distance,
        "target_distance": target_distance,
        "stop_price": entry_price - sign * stop_distance if stop_distance > 0 else 0.0,
        "target_price": entry_price + sign * target_distance if target_distance > 0 else 0.0,
        "quantity": quantity,
        "original_quantity": quantity,
        "remaining_quantity": quantity,
        "initial_risk": stop_distance * quantity,
        "bars_held": 0,
        "highest_price": entry_price,
        "lowest_price": entry_price,
        "breakeven_activated": False,
        "trailing_activated": False,
        "accrued_funding": 0.0,
        "funding_observed": False,
        "partial_targets": _partial_targets(
            definition,
            entry_price,
            direction,
            stop_distance=stop_distance,
        ),
        "partial_exit_count": 0,
        "realized_gross": 0.0,
        "realized_fees": 0.0,
    }


def _apply_frame_funding(position: dict[str, Any], frame: dict[str, Any]) -> None:
    if "funding_rate" not in frame or frame.get("funding_rate") is None:
        return
    rate = float(frame["funding_rate"])
    unit = str(frame.get("funding_rate_unit") or "percent")
    divisor = 10_000.0 if unit == "bps" else 100.0
    mark = float(frame.get("mark_price") or frame.get("price") or position["entry_price"])
    notional = abs(mark * float(position.get("remaining_quantity") or 0.0))
    direction_sign = 1.0 if position["direction"] == "bullish" else -1.0
    # Positive funding is paid by longs and received by shorts.
    position["accrued_funding"] = float(position.get("accrued_funding") or 0.0) + notional * rate / divisor * direction_sign
    position["funding_observed"] = True


def _partial_targets(
    definition: dict[str, Any],
    entry_price: float,
    direction: str,
    *,
    stop_distance: float,
) -> list[dict[str, Any]]:
    exit_action = definition.get("exit_action") or {}
    sign = 1.0 if direction == "bullish" else -1.0
    targets = []
    for leg in exit_action.get("legs") or []:
        if leg.get("type") != "take_profit":
            continue
        quantity_fraction = float(leg.get("qty_pct") or 0.0) / 100.0
        r_multiple = float(leg.get("r") or 0.0)
        if quantity_fraction > 0 and r_multiple > 0 and stop_distance > 0:
            targets.append({
                "price": entry_price + sign * stop_distance * r_multiple,
                "quantity_fraction": quantity_fraction,
                "filled": False,
            })
    return sorted(targets, key=lambda row: abs(float(row["price"]) - entry_price))


def _apply_partial_exits(
    position: dict[str, Any],
    frame: dict[str, Any],
    *,
    fee_bps: float,
    slippage_bps: float,
) -> bool:
    remaining = float(position.get("remaining_quantity") or 0.0)
    if remaining <= 0:
        return True
    high = float(frame.get("high", frame["price"]))
    low = float(frame.get("low", frame["price"]))
    original = float(position.get("original_quantity") or remaining)
    sign = 1.0 if position["direction"] == "bullish" else -1.0
    for target in position.get("partial_targets") or []:
        if target.get("filled"):
            continue
        target_price = float(target["price"])
        touched = high >= target_price if position["direction"] == "bullish" else low <= target_price
        if not touched:
            continue
        leg_quantity = min(remaining, original * float(target["quantity_fraction"]))
        if leg_quantity <= 0:
            continue
        exit_price = _slipped(target_price, position["direction"], slippage_bps, entering=False)
        position["realized_gross"] += (exit_price - float(position["entry_price"])) * sign * leg_quantity
        position["realized_fees"] += (float(position["entry_price"]) + exit_price) * leg_quantity * fee_bps / 10_000.0
        remaining -= leg_quantity
        position["remaining_quantity"] = max(0.0, remaining)
        position["partial_exit_count"] += 1
        position["last_partial_price"] = target_price
        target["filled"] = True
    return float(position.get("remaining_quantity") or 0.0) <= 1e-12


def _risk_distance(
    value: float,
    unit: str,
    entry_price: float,
    *,
    atr_value: float,
    initial_stop_distance: float = 0.0,
) -> float:
    if value <= 0:
        return 0.0
    if unit == "percent":
        return abs(entry_price) * value / 100.0
    if unit == "atr":
        return atr_value * value
    if unit == "r_multiple":
        return initial_stop_distance * value
    if unit != "points":
        raise ValueError(f"Unsupported risk unit: {unit}.")
    return value


def _position_quantity(
    risk: dict[str, Any],
    *,
    account_equity: float,
    entry_price: float,
    stop_distance: float,
) -> float:
    risk_pct = float(risk.get("risk_per_trade_pct") or 0.0)
    if risk_pct <= 0 or stop_distance <= 0:
        return 1.0
    lot_size = float(risk.get("lot_size") or 0.001)
    raw_quantity = account_equity * risk_pct / 100.0 / stop_distance
    quantity = math.floor(raw_quantity / lot_size) * lot_size if lot_size > 0 else raw_quantity
    max_leverage = float(risk.get("max_leverage") or 1.0)
    maximum_quantity = account_equity * max_leverage / entry_price if entry_price > 0 else quantity
    quantity = min(quantity, maximum_quantity)
    if lot_size > 0:
        quantity = math.floor(quantity / lot_size) * lot_size
    return max(0.0, round(quantity, 12))


def _frame_atr(candles: list[OhlcCandle], definition: dict[str, Any]) -> float | None:
    risk = definition.get("risk_policy") or {}
    exit_action = definition.get("exit_action") or {}
    parameters = exit_action.get("parameters") or {}
    period = int(risk.get("atr_period") or parameters.get("atr_period") or 14)
    evidence = evaluate_candle_indicator("atr", {"period": period}, candles)
    if evidence and evidence.get("available"):
        return float(evidence["value"])
    return None


def _close_trade(
    position: dict[str, Any],
    price: float,
    timestamp: str,
    reason: str,
    fee_bps: float,
    slippage_bps: float,
    funding_bps: float,
) -> BacktestTrade:
    exit_price = _slipped(price, position["direction"], slippage_bps, entering=False)
    sign = 1.0 if position["direction"] == "bullish" else -1.0
    quantity = float(position.get("remaining_quantity") or 0.0)
    original_quantity = float(position.get("original_quantity") or position.get("quantity") or 1.0)
    gross = float(position.get("realized_gross") or 0.0) + (exit_price - position["entry_price"]) * sign * quantity
    fees = float(position.get("realized_fees") or 0.0) + (position["entry_price"] + exit_price) * quantity * fee_bps / 10_000.0
    funding = (
        float(position.get("accrued_funding") or 0.0)
        if position.get("funding_observed")
        else abs(position["entry_price"]) * quantity * funding_bps / 10_000.0
    )
    net = gross - fees - funding
    initial_risk = float(position.get("initial_risk") or 0.0)
    notional = abs(float(position["entry_price"]) * original_quantity)
    return BacktestTrade(
        direction=position["direction"],
        entry_time=position["entry_time"],
        exit_time=timestamp,
        entry_price=round(position["entry_price"], 8),
        exit_price=round(exit_price, 8),
        gross_pnl=round(gross, 8),
        fees=round(fees, 8),
        funding_cost=round(funding, 8),
        net_pnl=round(net, 8),
        exit_reason=reason,
        quantity=round(original_quantity, 12),
        initial_risk=round(initial_risk, 8),
        r_multiple=round(net / initial_risk, 8) if initial_risk > 0 else 0.0,
        return_pct=round(net / notional * 100.0, 8) if notional > 0 else 0.0,
        partial_exits=int(position.get("partial_exit_count") or 0),
    )


def _report(
    definition: dict[str, Any],
    frames: list[dict[str, Any]],
    trades: list[BacktestTrade],
    fee_bps: float,
    slippage_bps: float,
    funding_bps: float,
    fill_mode: str,
    *,
    initial_capital: float,
) -> dict[str, Any]:
    net = [trade.net_pnl for trade in trades]
    wins = [value for value in net if value > 0]
    losses = [value for value in net if value < 0]
    r_multiples = [trade.r_multiple for trade in trades if trade.initial_risk > 0]
    equity = peak = drawdown = 0.0
    equity_curve = []
    for index, (trade, value) in enumerate(zip(trades, net), start=1):
        equity += value
        peak = max(peak, equity)
        drawdown = max(drawdown, peak - equity)
        equity_curve.append({
            "trade": index,
            "timestamp": trade.exit_time,
            "equity": round(equity, 8),
            "drawdown": round(peak - equity, 8),
            "account_equity": round(initial_capital + equity, 8),
            "return_pct": round(equity / initial_capital * 100.0, 8) if initial_capital else 0.0,
        })
    gross_profit = sum(wins)
    gross_loss = abs(sum(losses))
    distribution = {
        "wins": len(wins),
        "losses": len(losses),
        "breakeven": len([value for value in net if value == 0]),
        "best_trade": round(max(net), 8) if net else 0.0,
        "worst_trade": round(min(net), 8) if net else 0.0,
        "average_win": round(sum(wins) / len(wins), 8) if wins else 0.0,
        "average_loss": round(sum(losses) / len(losses), 8) if losses else 0.0,
        "long_trades": sum(1 for trade in trades if trade.direction == "bullish"),
        "short_trades": sum(1 for trade in trades if trade.direction == "bearish"),
        "average_r": round(sum(r_multiples) / len(r_multiples), 4) if r_multiples else 0.0,
    }
    return {
        "strategy_id": definition["id"],
        "frame_count": len(frames),
        "assumptions": {
            "fee_bps": fee_bps,
            "slippage_bps": slippage_bps,
            "funding_bps": funding_bps,
            "execution": "next_frame",
            "fill_mode": fill_mode,
            "initial_capital": initial_capital,
        },
        "metrics": {
            "total_trades": len(trades),
            "net_pnl": round(sum(net), 8),
            "win_rate": round(100.0 * len(wins) / len(trades), 2) if trades else 0.0,
            "profit_factor": round(gross_profit / gross_loss, 4) if gross_loss else None,
            "expectancy": round(sum(net) / len(trades), 8) if trades else 0.0,
            "max_drawdown": round(drawdown, 8),
            "net_return_pct": round(sum(net) / initial_capital * 100.0, 8) if initial_capital else 0.0,
            "max_drawdown_pct": round(drawdown / initial_capital * 100.0, 8) if initial_capital else 0.0,
        },
        "equity_curve": equity_curve,
        "distribution": distribution,
        "trades": [asdict(trade) for trade in trades],
    }


def _definition_rules(groups: list[dict[str, Any]]):
    for group in groups:
        yield from group.get("rules") or []
        yield from _definition_rules(group.get("children") or [])


def _definition_groups(definition: dict[str, Any]) -> list[dict[str, Any]]:
    return definition.get("groups") or definition.get("condition_groups") or []
