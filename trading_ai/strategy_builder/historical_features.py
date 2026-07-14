from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
from datetime import datetime, timedelta
import json
import math
from pathlib import Path
from statistics import median
from typing import Any, Iterable

from trading_ai.data_engine.indian_market_data import OhlcCandle
from trading_ai.strategy_builder.dynamic_indicators import resample_completed


@dataclass(frozen=True)
class HistoricalMetric:
    symbol: str
    metric: str
    captured_at: datetime
    value: float


def load_delta_metric_history(path: str | Path) -> list[HistoricalMetric]:
    rows: list[HistoricalMetric] = []
    with Path(path).open("r", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            payload = json.loads(line)
            rows.append(HistoricalMetric(
                symbol=str(payload["symbol"]),
                metric=str(payload["metric"]),
                captured_at=_timestamp(payload["captured_at"]),
                value=float(payload["value"]),
            ))
    return rows


def enrich_frames_with_delta_metrics(
    definition: dict[str, Any],
    frames: Iterable[dict[str, Any]],
    metrics: Iterable[HistoricalMetric],
    *,
    symbol: str,
    peer_candles: Iterable[OhlcCandle] | None = None,
    correlation_lookback: int = 48,
    maximum_staleness: timedelta = timedelta(minutes=10),
    funding_settlement_times: tuple[tuple[int, int], ...] = ((5, 30), (13, 30), (21, 30)),
) -> list[dict[str, Any]]:
    """Join historical Delta observations to completed-candle decision frames.

    Stored Delta timestamps are local-naive because the existing collectors use
    ``datetime.fromtimestamp``. The default settlement clock is therefore the
    documented India schedule. Metrics are joined no later than candle close,
    and funding is charged only when a settlement falls inside the candle.
    """
    source = list(frames)
    if not source:
        return []
    series = _series(metrics, symbol)
    timestamps = [_timestamp(frame["timestamp"]) for frame in source]
    typical_seconds = median(
        (right - left).total_seconds()
        for left, right in zip(timestamps, timestamps[1:])
        if right > left
    ) if len(timestamps) > 1 else 60.0
    interval = timedelta(seconds=max(1.0, typical_seconds))
    enriched: list[dict[str, Any]] = []
    previous_oi: float | None = None
    peer_prices = _peer_prices(peer_candles, typical_seconds) if peer_candles is not None else {}
    primary_returns: list[float] = []
    peer_returns: list[float] = []
    previous_primary: float | None = None
    previous_peer: float | None = None

    for index, (frame, start) in enumerate(zip(source, timestamps)):
        end = timestamps[index + 1] if index + 1 < len(timestamps) else start + interval
        result = {**frame, "rule_values": dict(frame.get("rule_values") or {})}
        mark = _asof(series.get("mark"), end, maximum_staleness)
        oi = _asof(series.get("oi"), end, maximum_staleness)
        funding_quote = _asof(series.get("funding"), end, maximum_staleness)
        if mark is not None:
            result["mark_price"] = mark
            if mark:
                result["basis_pct"] = (float(frame["price"]) - mark) / mark * 100.0
        if oi is not None:
            result["oi"] = oi
            result["oi_change"] = oi - previous_oi if previous_oi is not None else None
            result["open_interest_change"] = result["oi_change"]
            result["oi_change_pct"] = (
                (oi - previous_oi) / previous_oi * 100.0
                if previous_oi not in {None, 0.0}
                else None
            )
            previous_oi = oi
        if funding_quote is not None:
            result["funding_quote_rate"] = funding_quote
        peer_price = peer_prices.get(start)
        primary_price = float(frame["price"])
        if peer_price is not None and previous_primary and previous_peer:
            primary_returns.append(math.log(primary_price / previous_primary))
            peer_returns.append(math.log(peer_price / previous_peer))
            if len(primary_returns) >= correlation_lookback:
                result["btc_eth_correlation"] = _correlation(
                    primary_returns[-correlation_lookback:],
                    peer_returns[-correlation_lookback:],
                )
        if peer_price is not None:
            previous_primary, previous_peer = primary_price, peer_price
        settlement_rates = [
            rate
            for settlement in _settlements(start, end, funding_settlement_times)
            if (rate := _asof(series.get("funding"), settlement, maximum_staleness)) is not None
        ]
        if settlement_rates:
            result["funding_rate"] = sum(settlement_rates)
            result["funding_rate_unit"] = "percent"
            result["funding_event_count"] = len(settlement_rates)
        _add_metric_rule_evidence(definition, result)
        enriched.append(result)
    return enriched


def _series(
    metrics: Iterable[HistoricalMetric],
    symbol: str,
) -> dict[str, tuple[list[datetime], list[float]]]:
    grouped: dict[str, list[tuple[datetime, float]]] = {}
    for row in metrics:
        if row.symbol == symbol:
            grouped.setdefault(row.metric, []).append((row.captured_at, row.value))
    result = {}
    for metric, values in grouped.items():
        values.sort(key=lambda row: row[0])
        result[metric] = ([row[0] for row in values], [row[1] for row in values])
    return result


def _asof(
    series: tuple[list[datetime], list[float]] | None,
    timestamp: datetime,
    maximum_staleness: timedelta,
) -> float | None:
    if not series:
        return None
    times, values = series
    index = bisect_right(times, timestamp) - 1
    if index < 0 or timestamp - times[index] > maximum_staleness:
        return None
    return values[index]


def _settlements(
    start: datetime,
    end: datetime,
    schedule: tuple[tuple[int, int], ...],
) -> list[datetime]:
    result = []
    day = start.date()
    while datetime.combine(day, datetime.min.time()) < end:
        for hour, minute in schedule:
            timestamp = datetime.combine(day, datetime.min.time()).replace(hour=hour, minute=minute)
            if start <= timestamp < end:
                result.append(timestamp)
        day += timedelta(days=1)
    return result


def _add_metric_rule_evidence(definition: dict[str, Any], frame: dict[str, Any]) -> None:
    aliases = {
        "funding_rate": frame.get("funding_quote_rate"),
        "funding_rate_abs": _absolute(frame.get("funding_quote_rate")),
        "basis_abs": _absolute(frame.get("basis_pct")),
        "open_interest_change": frame.get("open_interest_change"),
    }
    for group in definition.get("condition_groups") or []:
        for rule in group.get("rules") or []:
            rule_id = str(rule.get("id") or "")
            if rule.get("type") == "market_condition":
                metric = str(rule.get("metric") or "")
                value = aliases.get(metric, frame.get(metric))
            elif rule.get("type") == "indicator_condition" and rule.get("indicator") in {
                "funding_rate", "open_interest_change",
            }:
                value = aliases.get(str(rule.get("indicator")))
            else:
                continue
            frame["rule_values"][rule_id] = {
                "available": value is not None,
                "value": value,
                "is_stale": False,
                "reason": f"historical {rule.get('metric') or rule.get('indicator')}={value}",
            }


def _peer_prices(
    candles: Iterable[OhlcCandle],
    interval_seconds: float,
) -> dict[datetime, float]:
    timeframe = {
        60: "1m", 300: "5m", 900: "15m", 3600: "1h", 14400: "4h",
    }.get(int(interval_seconds))
    if timeframe is None:
        return {}
    return {
        candle.interval_start.replace(tzinfo=None): float(candle.close)
        for candle in resample_completed(list(candles), timeframe)
    }


def _correlation(left: list[float], right: list[float]) -> float | None:
    if len(left) != len(right) or len(left) < 2:
        return None
    left_mean = sum(left) / len(left)
    right_mean = sum(right) / len(right)
    covariance = sum((x - left_mean) * (y - right_mean) for x, y in zip(left, right))
    left_variance = sum((x - left_mean) ** 2 for x in left)
    right_variance = sum((y - right_mean) ** 2 for y in right)
    denominator = math.sqrt(left_variance * right_variance)
    return covariance / denominator if denominator else None


def _absolute(value: Any) -> float | None:
    return abs(float(value)) if value is not None else None


def _timestamp(value: Any) -> datetime:
    return datetime.fromisoformat(str(value).replace("Z", "+00:00")).replace(tzinfo=None)
