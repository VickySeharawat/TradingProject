from __future__ import annotations

import math
from typing import Any

from trading_ai.data_engine.indian_market_data import OhlcCandle


PRICE_SOURCES = {"open", "high", "low", "close", "typical_price"}
PRICE_REFERENCES = {
    "ema",
    "vwap",
    "previous_close",
    "rolling_range",
    "bollinger",
    "candle_open",
}
PRICE_NORMALIZATIONS = {"points", "percent", "atr"}
DIRECTION_MODES = {"trend", "reversion", "filter"}


def evaluate_price_condition(
    rule: dict[str, Any],
    candles: list[OhlcCandle],
) -> dict[str, Any]:
    """Evaluate a relative price rule from completed candles only."""
    if not candles:
        return _missing("No completed candles are available for the price condition.")
    source = str(rule.get("source") or "close")
    if source not in PRICE_SOURCES:
        return _missing(f"Unsupported price source: {source}.")
    reference = dict(rule.get("reference") or {"type": "previous_close"})
    reference_type = str(reference.get("type") or "previous_close")
    if reference_type not in PRICE_REFERENCES:
        return _missing(f"Unsupported price reference: {reference_type}.")
    direction_mode = str(rule.get("direction_mode") or "trend")
    if direction_mode not in DIRECTION_MODES:
        return _missing(f"Unsupported price direction mode: {direction_mode}.")
    normalization = str(rule.get("normalization") or "percent")
    if normalization not in PRICE_NORMALIZATIONS:
        return _missing(f"Unsupported price normalization: {normalization}.")

    latest = candles[-1]
    actual = _source_value(latest, source)
    resolved = _reference_values(reference_type, reference, candles)
    if resolved is None:
        return _missing("Price condition does not have enough completed history.")
    lower, upper, center = resolved
    raw_direction = _raw_direction(actual, lower, upper, center)
    distance_points = _distance_from_reference(actual, raw_direction, lower, upper, center)
    atr_value = _atr(candles, int(rule.get("atr_period") or 14))
    normalized_distance = _normalize_distance(
        distance_points,
        actual=actual,
        reference=center,
        normalization=normalization,
        atr_value=atr_value,
    )
    minimum_distance = float(rule.get("minimum_distance") or 0.0)
    direction = raw_direction if abs(normalized_distance) >= minimum_distance else "neutral"
    if direction_mode == "reversion":
        direction = {"bullish": "bearish", "bearish": "bullish"}.get(direction, direction)
    if direction_mode == "filter":
        direction = "neutral"
    return {
        "indicator": "price_condition",
        "available": True,
        "is_stale": False,
        "direction": direction,
        "value": direction,
        "values": {
            "source": source,
            "actual_price": actual,
            "reference_type": reference_type,
            "reference_price": center,
            "lower_reference": lower,
            "upper_reference": upper,
            "distance_points": distance_points,
            "normalized_distance": normalized_distance,
            "normalization": normalization,
            "minimum_distance": minimum_distance,
            "atr": atr_value,
            "direction_mode": direction_mode,
        },
        "reason": (
            f"{source}={actual:.8f}, {reference_type}={center:.8f}, "
            f"distance={normalized_distance:.6f} {normalization}, direction={direction}."
        ),
    }


def _reference_values(
    reference_type: str,
    reference: dict[str, Any],
    candles: list[OhlcCandle],
) -> tuple[float, float, float] | None:
    closes = [float(row.close) for row in candles]
    if reference_type == "ema":
        period = int(reference.get("period") or 50)
        if period <= 0 or len(closes) < period:
            return None
        value = _ema(closes, period)
        return value, value, value
    if reference_type == "vwap":
        value = float(candles[-1].vwap)
        return value, value, value
    if reference_type == "previous_close":
        if len(candles) < 2:
            return None
        value = float(candles[-2].close)
        return value, value, value
    if reference_type == "candle_open":
        value = float(candles[-1].open)
        return value, value, value
    if reference_type == "rolling_range":
        lookback = int(reference.get("lookback") or 20)
        if lookback <= 0 or len(candles) < lookback + 1:
            return None
        prior = candles[-lookback - 1 : -1]
        lower = min(float(row.low) for row in prior)
        upper = max(float(row.high) for row in prior)
        return lower, upper, (lower + upper) / 2.0
    if reference_type == "bollinger":
        period = int(reference.get("period") or 20)
        deviation = float(reference.get("deviation") or 2.0)
        if period <= 0 or len(closes) < period:
            return None
        window = closes[-period:]
        middle = sum(window) / period
        standard = math.sqrt(sum((value - middle) ** 2 for value in window) / period)
        return middle - deviation * standard, middle + deviation * standard, middle
    return None


def _raw_direction(actual: float, lower: float, upper: float, center: float) -> str:
    if lower != upper:
        if actual > upper:
            return "bullish"
        if actual < lower:
            return "bearish"
        return "neutral"
    if actual > center:
        return "bullish"
    if actual < center:
        return "bearish"
    return "neutral"


def _distance_from_reference(actual: float, direction: str, lower: float, upper: float, center: float) -> float:
    if direction == "bullish":
        return actual - upper
    if direction == "bearish":
        return actual - lower
    return actual - center


def _normalize_distance(
    distance: float,
    *,
    actual: float,
    reference: float,
    normalization: str,
    atr_value: float | None,
) -> float:
    if normalization == "points":
        return distance
    if normalization == "atr":
        return distance / atr_value if atr_value else 0.0
    denominator = abs(reference) or abs(actual)
    return distance / denominator * 100.0 if denominator else 0.0


def _source_value(candle: OhlcCandle, source: str) -> float:
    if source == "typical_price":
        return (float(candle.high) + float(candle.low) + float(candle.close)) / 3.0
    return float(getattr(candle, source))


def _ema(values: list[float], period: int) -> float:
    alpha = 2.0 / (period + 1.0)
    result = float(values[0])
    for value in values[1:]:
        result = alpha * float(value) + (1.0 - alpha) * result
    return result


def _atr(candles: list[OhlcCandle], period: int) -> float | None:
    if period <= 0 or len(candles) < period + 1:
        return None
    ranges = [
        max(
            float(current.high) - float(current.low),
            abs(float(current.high) - float(previous.close)),
            abs(float(current.low) - float(previous.close)),
        )
        for previous, current in zip(candles[:-1], candles[1:])
    ]
    return sum(ranges[-period:]) / period


def _missing(reason: str) -> dict[str, Any]:
    return {
        "indicator": "price_condition",
        "available": False,
        "is_stale": False,
        "reason": reason,
    }
