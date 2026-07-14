from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


@dataclass(frozen=True)
class RuleEvidence:
    rule_id: str
    symbol: str
    timeframe: str
    source: str
    available: bool
    is_stale: bool
    is_closed: bool
    value: Any
    values: dict[str, Any]
    reason: str
    timestamp: datetime
    latency_ms: float | None = None
    candle_time: str | None = None
    warmup_status: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, evidence: dict[str, Any]) -> "RuleEvidence":
        timestamp = _parse_timestamp(
            evidence.get("timestamp")
            or evidence.get("source_timestamp")
            or evidence.get("candle_close_time")
            or evidence.get("candle_time")
        )
        return cls(
            rule_id=str(evidence.get("rule_id") or ""),
            symbol=str(evidence.get("symbol") or ""),
            timeframe=str(evidence.get("timeframe") or ""),
            source=str(evidence.get("source") or ""),
            available=bool(evidence.get("available", False)),
            is_stale=bool(evidence.get("is_stale", False)),
            is_closed=bool(evidence.get("is_closed", False)),
            value=evidence.get("value", evidence.get("direction")),
            values=dict(evidence.get("values") or {}),
            reason=str(evidence.get("reason") or ""),
            timestamp=timestamp,
            latency_ms=_optional_float(evidence.get("latency_ms")),
            candle_time=evidence.get("candle_time") or evidence.get("candle_close_time"),
            warmup_status=dict(evidence.get("warmup_status") or evidence.get("warmup") or {}),
        )

    def to_dict(self) -> dict[str, Any]:
        payload = {
            "rule_id": self.rule_id,
            "symbol": self.symbol,
            "timeframe": self.timeframe,
            "source": self.source,
            "available": self.available,
            "is_stale": self.is_stale,
            "is_closed": self.is_closed,
            "value": self.value,
            "values": dict(self.values),
            "reason": self.reason,
            "timestamp": self.timestamp.isoformat(),
            "latency_ms": self.latency_ms,
            "candle_time": self.candle_time,
            "warmup_status": dict(self.warmup_status),
        }
        return payload


def normalize_rule_evidence(
    evidence: dict[str, Any] | None,
    *,
    rule: dict[str, Any],
    symbol: str | None = None,
) -> dict[str, Any]:
    """Return the v1 normalized evidence envelope while preserving old fields."""
    source = evidence or {}
    timeframe = str(source.get("timeframe") or rule.get("timeframe") or "")
    indicator = str(source.get("indicator") or rule.get("indicator") or "")
    available = bool(source) and bool(source.get("available", True))
    is_stale = bool(source.get("is_stale", False))
    actual_value = source.get("value", source.get("direction"))
    expected = rule.get("value")
    candle_time = source.get("candle_time") or source.get("candle_close_time")
    timestamp = source.get("timestamp") or source.get("source_timestamp") or candle_time or utc_timestamp()
    warmup = source.get("warmup") or _warmup_from_source(source)
    normalized = dict(source)
    normalized.update(
        {
            "rule_id": str(rule.get("id") or source.get("rule_id") or ""),
            "indicator": indicator or None,
            "symbol": source.get("symbol") or symbol,
            "timeframe": timeframe or None,
            "source": source.get("source") or _default_source(indicator, timeframe),
            "available": available,
            "is_stale": is_stale,
            "is_closed": bool(source.get("is_closed", True)),
            "candle_time": candle_time,
            "latency_ms": source.get("latency_ms"),
            "warmup": warmup,
            "warmup_status": warmup or {},
            "timestamp": timestamp,
            "value": actual_value,
            "values": source.get("values") or _values_from_source(indicator, actual_value),
            "operator": str(rule.get("operator") or source.get("operator") or ""),
            "expected": expected,
            "score_contribution": 0.0,
            "reason": str(source.get("reason") or ("Evidence unavailable or stale." if not available else "Evidence available.")),
        }
    )
    return normalized


def enrich_candle_evidence(
    evidence: dict[str, Any],
    *,
    rule: dict[str, Any],
    symbol: str | None,
    candle_open_time: str | None,
    candle_close_time: str | None,
    required_warmup: int | None,
    available_candles: int,
) -> dict[str, Any]:
    warmup = {
        "required": required_warmup,
        "available": available_candles,
        "passed": required_warmup is None or available_candles >= required_warmup,
    }
    return {
        **evidence,
        "rule_id": str(rule.get("id") or ""),
        "symbol": symbol,
        "timeframe": str(rule.get("timeframe") or "1m"),
        "source": f"delta_candlestick_{rule.get('timeframe') or '1m'}",
        "candle_open_time": candle_open_time,
        "candle_close_time": candle_close_time,
        "is_closed": True,
        "latency_ms": None,
        "warmup": warmup,
    }


def estimate_required_warmup(indicator: str, params: dict[str, Any]) -> int | None:
    try:
        if indicator in {"ema_9_21", "ema_fast_slow", "ema_cross"}:
            return int(max(int(params.get("fast", 9)), int(params.get("slow", 21))) * 4)
        if indicator == "rsi":
            return int(params.get("period", 14)) * 5
        if indicator == "macd":
            return int(params.get("slow", 26)) * 5
        if indicator == "atr":
            return int(params.get("period", 14)) * 5
        if indicator == "bollinger_bands":
            return int(params.get("period", 20)) * 4
        if indicator == "stochastic":
            return int(params.get("period", 14)) * 4
        if indicator == "adx":
            return int(params.get("period", 14)) * 6
        if indicator == "range_breakout":
            return int(params.get("lookback", 20)) + 2
        if indicator in {"order_block_retest", "order_block_invalidation", "relative_volume", "volume_spike"}:
            return int(params.get("lookback", 12 if indicator.startswith("order_block") else 20)) + 1
    except (TypeError, ValueError):
        return None
    return None


def _default_source(indicator: str, timeframe: str) -> str | None:
    if not indicator:
        return None
    if timeframe:
        return f"strategy_builder.{indicator}.{timeframe}"
    return f"strategy_builder.{indicator}"


def _warmup_from_source(source: dict[str, Any]) -> dict[str, Any] | None:
    history_count = source.get("history_count")
    if history_count is None:
        return None
    try:
        available = int(history_count)
    except (TypeError, ValueError):
        return None
    return {"required": None, "available": available, "passed": available > 0}


def _values_from_source(indicator: str, actual_value: Any) -> dict[str, Any]:
    if not indicator:
        return {}
    return {indicator: actual_value}


def utc_timestamp() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_timestamp(value: Any) -> datetime:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value
    if isinstance(value, str) and value:
        try:
            normalized = value.replace("Z", "+00:00")
            parsed = datetime.fromisoformat(normalized)
            if parsed.tzinfo is None:
                return parsed.replace(tzinfo=timezone.utc)
            return parsed
        except ValueError:
            pass
    return datetime.now(timezone.utc)


def _optional_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
