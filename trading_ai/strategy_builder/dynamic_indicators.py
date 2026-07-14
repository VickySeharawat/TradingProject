from __future__ import annotations

from datetime import datetime
import math
from typing import Any

from trading_ai.data_engine.indian_market_data import OhlcCandle


TIMEFRAME_SECONDS = {
    "1m": 60,
    "3m": 180,
    "5m": 300,
    "15m": 900,
    "30m": 1_800,
    "1h": 3_600,
    "4h": 14_400,
    "1d": 86_400,
}


def resample_completed(candles: list[OhlcCandle], timeframe: str) -> list[OhlcCandle]:
    seconds = TIMEFRAME_SECONDS.get(timeframe)
    if seconds is None:
        raise ValueError(f"Unsupported strategy timeframe: {timeframe}.")
    if not candles:
        return []
    source_intervals = {int(row.interval_seconds) for row in candles}
    if len(source_intervals) != 1:
        raise ValueError("Candle resampling requires one consistent source interval.")
    source_seconds = next(iter(source_intervals))
    if source_seconds <= 0:
        raise ValueError("Source candle interval must be greater than zero.")
    if seconds < source_seconds:
        raise ValueError(
            f"Cannot resample {source_seconds}-second candles down to {timeframe}."
        )
    if seconds % source_seconds:
        raise ValueError(
            f"Strategy timeframe {timeframe} is not divisible by the "
            f"{source_seconds}-second source interval."
        )
    if seconds == source_seconds:
        return list(candles)
    grouped: dict[int, list[OhlcCandle]] = {}
    for candle in candles:
        epoch = int(candle.interval_start.timestamp())
        grouped.setdefault(epoch - epoch % seconds, []).append(candle)
    result = []
    required = seconds // source_seconds
    for bucket, rows in sorted(grouped.items()):
        rows.sort(key=lambda row: row.interval_start)
        row_epochs = [int(row.interval_start.timestamp()) for row in rows]
        expected_epochs = [bucket + offset * source_seconds for offset in range(required)]
        if row_epochs != expected_epochs:
            continue
        volume = sum(row.volume_delta for row in rows)
        timezone_info = rows[0].interval_start.tzinfo
        result.append(OhlcCandle(
            symbol=rows[0].symbol,
            interval_start=datetime.fromtimestamp(bucket, tz=timezone_info),
            interval_seconds=seconds,
            open=rows[0].open,
            high=max(row.high for row in rows),
            low=min(row.low for row in rows),
            close=rows[-1].close,
            volume_delta=volume,
            oi=rows[-1].oi,
            vwap=(sum(row.vwap * max(row.volume_delta, 0) for row in rows) / volume if volume > 0 else sum(row.vwap for row in rows) / len(rows)),
            tick_count=sum(row.tick_count for row in rows),
        ))
    return result


def evaluate_candle_indicator(
    indicator: str,
    params: dict[str, Any],
    candles: list[OhlcCandle],
) -> dict[str, Any] | None:
    if not candles:
        return None
    closes = [float(row.close) for row in candles]
    if indicator in {"ema_9_21", "ema_fast_slow", "ema_cross"}:
        fast_period = int(params.get("fast", 9))
        slow_period = int(params.get("slow", 21))
        if len(closes) < slow_period:
            return _missing(indicator, f"Need {slow_period} completed candles; have {len(closes)}.")
        fast, slow = _ema(closes, fast_period)[-1], _ema(closes, slow_period)[-1]
        direction = "bullish" if fast > slow else "bearish" if fast < slow else "neutral"
        return _direction(indicator, direction, {"ema_fast": fast, "ema_slow": slow, "distance_pct": (fast - slow) / slow * 100 if slow else 0})
    if indicator == "rsi":
        period = int(params.get("period", 14))
        if len(closes) < period + 1:
            return _missing(indicator, f"Need {period + 1} completed candles; have {len(closes)}.")
        gains = [max(closes[index] - closes[index - 1], 0.0) for index in range(len(closes) - period, len(closes))]
        losses = [max(closes[index - 1] - closes[index], 0.0) for index in range(len(closes) - period, len(closes))]
        average_gain, average_loss = sum(gains) / period, sum(losses) / period
        value = 100.0 if average_loss == 0 else 100.0 - 100.0 / (1.0 + average_gain / average_loss)
        return _numeric(indicator, value, previous=None)
    if indicator == "macd":
        fast_period, slow_period, signal_period = int(params.get("fast", 12)), int(params.get("slow", 26)), int(params.get("signal", 9))
        if len(closes) < slow_period + signal_period:
            return _missing(indicator, f"Need {slow_period + signal_period} completed candles; have {len(closes)}.")
        fast, slow = _ema(closes, fast_period), _ema(closes, slow_period)
        line = [fast[index] - slow[index] for index in range(len(closes))]
        signal = _ema(line, signal_period)
        direction = "bullish" if line[-1] > signal[-1] else "bearish" if line[-1] < signal[-1] else "neutral"
        return _direction(indicator, direction, {"macd": line[-1], "signal": signal[-1], "histogram": line[-1] - signal[-1]})
    if indicator == "supertrend":
        period = int(params.get("atr_period", params.get("period", 10)))
        multiplier = float(params.get("multiplier", 3.0))
        if len(candles) < period:
            return _missing(indicator, f"Need {period} completed candles; have {len(candles)}.")
        value = _supertrend(candles, period=period, multiplier=multiplier)
        if value is None:
            return _missing(indicator, "SuperTrend could not be calculated from completed candles.")
        direction = "bullish" if candles[-1].close > value else "bearish" if candles[-1].close < value else "neutral"
        return _direction(indicator, direction, {"supertrend": value, "close": candles[-1].close, "atr_period": period, "multiplier": multiplier})
    if indicator == "atr":
        period = int(params.get("period", 14))
        values = _true_ranges(candles)
        if len(values) < period:
            return _missing(indicator, f"Need {period + 1} completed candles; have {len(candles)}.")
        current = sum(values[-period:]) / period
        previous = sum(values[-period - 1:-1]) / period if len(values) > period else None
        return _numeric(indicator, current, previous=previous)
    if indicator == "bollinger_bands":
        period, deviation = int(params.get("period", 20)), float(params.get("deviation", 2.0))
        if len(closes) < period:
            return _missing(indicator, f"Need {period} completed candles; have {len(closes)}.")
        window = closes[-period:]
        middle = sum(window) / period
        standard = math.sqrt(sum((value - middle) ** 2 for value in window) / period)
        upper, lower = middle + deviation * standard, middle - deviation * standard
        percent_b = (closes[-1] - lower) / (upper - lower) if upper != lower else 0.5
        return _numeric(indicator, percent_b, values={"middle": middle, "upper": upper, "lower": lower, "percent_b": percent_b})
    if indicator == "stochastic":
        period = int(params.get("period", 14))
        if len(candles) < period:
            return _missing(indicator, f"Need {period} completed candles; have {len(candles)}.")
        window = candles[-period:]
        highest, lowest = max(row.high for row in window), min(row.low for row in window)
        value = (candles[-1].close - lowest) / (highest - lowest) * 100 if highest != lowest else 50.0
        return _numeric(indicator, value)
    if indicator == "adx":
        period = int(params.get("period", 14))
        if len(candles) < period + 1:
            return _missing(indicator, f"Need {period + 1} completed candles; have {len(candles)}.")
        plus_dm, minus_dm, ranges = [], [], _true_ranges(candles)
        for previous, current in zip(candles[:-1], candles[1:]):
            up, down = current.high - previous.high, previous.low - current.low
            plus_dm.append(up if up > down and up > 0 else 0.0)
            minus_dm.append(down if down > up and down > 0 else 0.0)
        atr_sum = sum(ranges[-period:])
        plus_di = 100 * sum(plus_dm[-period:]) / atr_sum if atr_sum else 0.0
        minus_di = 100 * sum(minus_dm[-period:]) / atr_sum if atr_sum else 0.0
        adx = 100 * abs(plus_di - minus_di) / (plus_di + minus_di) if plus_di + minus_di else 0.0
        return _numeric(indicator, adx, values={"adx": adx, "plus_di": plus_di, "minus_di": minus_di})
    if indicator == "vwap":
        value = (candles[-1].close - candles[-1].vwap) / candles[-1].vwap * 100 if candles[-1].vwap else 0.0
        direction = "bullish" if value > 0 else "bearish" if value < 0 else "neutral"
        return _direction(indicator, direction, {"price_vs_vwap_pct": value})
    if indicator == "range_breakout":
        lookback = int(params.get("lookback", 20))
        if len(candles) < lookback + 1:
            return _missing(indicator, f"Need {lookback + 1} completed candles; have {len(candles)}.")
        prior = candles[-lookback - 1:-1]
        direction = "bullish" if candles[-1].close > max(row.high for row in prior) else "bearish" if candles[-1].close < min(row.low for row in prior) else "neutral"
        return _direction(indicator, direction, {"prior_high": max(row.high for row in prior), "prior_low": min(row.low for row in prior)})
    if indicator == "hh_ll_structure":
        lookback = int(params.get("lookback", 6))
        if len(candles) < lookback * 2:
            return _missing(indicator, f"Need {lookback * 2} completed candles; have {len(candles)}.")
        previous = candles[-lookback * 2:-lookback]
        current = candles[-lookback:]
        previous_high, current_high = max(row.high for row in previous), max(row.high for row in current)
        previous_low, current_low = min(row.low for row in previous), min(row.low for row in current)
        higher_high = current_high > previous_high
        higher_low = current_low > previous_low
        lower_low = current_low < previous_low
        lower_high = current_high < previous_high
        direction = "bullish" if higher_high and higher_low else "bearish" if lower_low and lower_high else "neutral"
        return _direction(indicator, direction, {
            "previous_high": previous_high,
            "current_high": current_high,
            "previous_low": previous_low,
            "current_low": current_low,
            "higher_high": higher_high,
            "higher_low": higher_low,
            "lower_low": lower_low,
            "lower_high": lower_high,
        })
    if indicator in {"order_block_retest", "order_block_invalidation"}:
        lookback = int(params.get("lookback", 12))
        impulse_multiplier = float(params.get("impulse_multiplier", 1.5))
        if len(candles) < lookback + 1:
            return _missing(indicator, f"Need {lookback + 1} completed candles; have {len(candles)}.")
        block = _latest_order_block(candles[-lookback - 1:-1], impulse_multiplier=impulse_multiplier)
        if block is None:
            return _missing(indicator, "No completed order-block impulse found.")
        latest = candles[-1]
        if block["bias"] == "bullish":
            retested = latest.low <= block["zone_high"] and latest.close > block["zone_high"]
            invalidated = latest.close < block["zone_low"]
            direction = "bullish" if retested else "bearish" if invalidated else "neutral"
        else:
            retested = latest.high >= block["zone_low"] and latest.close < block["zone_low"]
            invalidated = latest.close > block["zone_high"]
            direction = "bearish" if retested else "bullish" if invalidated else "neutral"
        if indicator == "order_block_invalidation":
            direction = "bearish" if block["bias"] == "bullish" and invalidated else "bullish" if block["bias"] == "bearish" and invalidated else "neutral"
        return _direction(indicator, direction, {
            **block,
            "latest_close": latest.close,
            "latest_high": latest.high,
            "latest_low": latest.low,
            "retested": retested,
            "invalidated": invalidated,
        })
    if indicator in {"relative_volume", "volume_spike"}:
        lookback = int(params.get("lookback", 20))
        threshold = float(params.get("threshold", 1.5))
        if len(candles) < lookback + 1:
            return _missing(indicator, f"Need {lookback + 1} completed candles; have {len(candles)}.")
        baseline = [max(0.0, float(row.volume_delta)) for row in candles[-lookback - 1:-1]]
        average = sum(baseline) / len(baseline) if baseline else 0.0
        current = max(0.0, float(candles[-1].volume_delta))
        relative = current / average if average else 0.0
        if indicator == "relative_volume":
            return _numeric(indicator, relative, values={"relative_volume": relative, "current_volume": current, "average_volume": average})
        direction = "bullish" if relative >= threshold and candles[-1].close > candles[-1].open else "bearish" if relative >= threshold and candles[-1].close < candles[-1].open else "neutral"
        return _direction(indicator, direction, {"relative_volume": relative, "threshold": threshold, "current_volume": current, "average_volume": average})
    return None


def _ema(values: list[float], period: int) -> list[float]:
    if period <= 0:
        raise ValueError("EMA period must be positive.")
    alpha = 2.0 / (period + 1.0)
    result = [float(values[0])]
    for value in values[1:]:
        result.append(alpha * float(value) + (1.0 - alpha) * result[-1])
    return result


def _true_ranges(candles: list[OhlcCandle]) -> list[float]:
    return [
        max(current.high - current.low, abs(current.high - previous.close), abs(current.low - previous.close))
        for previous, current in zip(candles[:-1], candles[1:])
    ]


def _supertrend(
    candles: list[OhlcCandle],
    *,
    period: int = 10,
    multiplier: float = 3.0,
) -> float | None:
    if len(candles) < period:
        return None
    true_ranges = [candles[0].high - candles[0].low]
    for previous, current in zip(candles[:-1], candles[1:]):
        true_ranges.append(
            max(
                current.high - current.low,
                abs(current.high - previous.close),
                abs(current.low - previous.close),
            )
        )

    final_upper = None
    final_lower = None
    supertrend = None
    for index, row in enumerate(candles):
        if index < period - 1:
            continue
        atr = sum(true_ranges[index - period + 1:index + 1]) / period
        midpoint = (row.high + row.low) / 2
        basic_upper = midpoint + (multiplier * atr)
        basic_lower = midpoint - (multiplier * atr)
        if final_upper is None or final_lower is None or supertrend is None:
            final_upper = basic_upper
            final_lower = basic_lower
            supertrend = final_upper if row.close <= final_upper else final_lower
            continue
        previous = candles[index - 1]
        previous_upper = final_upper
        previous_lower = final_lower
        previous_supertrend = supertrend
        final_upper = (
            basic_upper
            if basic_upper < previous_upper or previous.close > previous_upper
            else previous_upper
        )
        final_lower = (
            basic_lower
            if basic_lower > previous_lower or previous.close < previous_lower
            else previous_lower
        )
        if previous_supertrend == previous_upper:
            supertrend = final_upper if row.close <= final_upper else final_lower
        else:
            supertrend = final_lower if row.close >= final_lower else final_upper
    return supertrend


def _latest_order_block(candles: list[OhlcCandle], *, impulse_multiplier: float) -> dict[str, Any] | None:
    bodies = [abs(float(row.close) - float(row.open)) for row in candles]
    average_body = sum(bodies) / len(bodies) if bodies else 0.0
    if average_body <= 0:
        return None
    for candle, body in reversed(list(zip(candles, bodies))):
        if body < average_body * impulse_multiplier:
            continue
        bullish = candle.close > candle.open
        return {
            "bias": "bullish" if bullish else "bearish",
            "zone_low": min(candle.open, candle.close, candle.low),
            "zone_high": max(candle.open, candle.close, candle.high),
            "impulse_body": body,
            "average_body": average_body,
            "impulse_at": candle.interval_start.isoformat(),
        }
    return None


def _missing(indicator: str, reason: str) -> dict[str, Any]:
    return {"indicator": indicator, "available": False, "is_stale": False, "reason": reason}


def _direction(indicator: str, direction: str, values: dict[str, Any]) -> dict[str, Any]:
    return {"indicator": indicator, "available": True, "is_stale": False, "direction": direction, "value": direction, "values": values, "reason": f"{indicator} is {direction}."}


def _numeric(indicator: str, value: float, *, previous: float | None = None, values: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"indicator": indicator, "available": True, "is_stale": False, "value": float(value), "previous": previous, "values": values or {indicator: float(value)}, "reason": f"{indicator}={float(value):.6f}"}
