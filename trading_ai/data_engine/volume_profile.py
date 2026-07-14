from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date
from math import floor

from trading_ai.data_engine.indian_market_data import OhlcCandle


DEFAULT_BUCKET_SIZES = {
    "BANKNIFTY": 50.0,
    "NIFTY": 25.0,
    "FINNIFTY": 25.0,
}


@dataclass(frozen=True)
class CandleVolumeProfile:
    symbol: str
    bucket_size: float
    total_volume: int
    bucket_count: int
    point_of_control: float | None
    high_volume_node: float | None
    low_volume_node: float | None
    value_area_low: float | None
    value_area_high: float | None
    latest_close: float | None
    latest_price_location: str

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class CompletedSessionVolumeProfile:
    session_date: date
    profile: CandleVolumeProfile
    derivative_expiry: str | None = None

    def to_dict(self) -> dict:
        return {
            "session_date": self.session_date.isoformat(),
            "derivative_expiry": self.derivative_expiry,
            "profile": self.profile.to_dict(),
        }


@dataclass(frozen=True)
class SessionVolumeProfileHistory:
    symbol: str
    max_completed_sessions: int
    latest_session_excluded: bool
    expiry_transition_policy: str
    completed_sessions: list[CompletedSessionVolumeProfile]
    value_migration: str

    def to_dict(self) -> dict:
        return {
            "symbol": self.symbol,
            "max_completed_sessions": self.max_completed_sessions,
            "latest_session_excluded": self.latest_session_excluded,
            "expiry_transition_policy": self.expiry_transition_policy,
            "completed_sessions": [session.to_dict() for session in self.completed_sessions],
            "value_migration": self.value_migration,
        }


class CandleVolumeProfileCalculator:
    def __init__(
        self,
        *,
        bucket_sizes: dict[str, float] | None = None,
        value_area_fraction: float = 0.70,
    ) -> None:
        self.bucket_sizes = {**DEFAULT_BUCKET_SIZES, **(bucket_sizes or {})}
        if not 0 < value_area_fraction <= 1:
            raise ValueError("Value-area fraction must be between zero and one.")
        self.value_area_fraction = value_area_fraction

    def calculate(self, symbol: str, candles: list[OhlcCandle]) -> CandleVolumeProfile:
        bucket_size = self.bucket_sizes.get(symbol)
        if bucket_size is None or bucket_size <= 0:
            raise ValueError(f"Volume-profile bucket size is not configured for {symbol}.")
        ordered = sorted(candles, key=lambda candle: candle.interval_start)
        volumes: dict[float, int] = {}
        for candle in ordered:
            bucket = floor(candle.close / bucket_size) * bucket_size
            volumes[bucket] = volumes.get(bucket, 0) + max(0, candle.volume_delta)
        positive_volumes = {bucket: volume for bucket, volume in volumes.items() if volume > 0}
        latest_close = ordered[-1].close if ordered else None
        if not positive_volumes:
            return CandleVolumeProfile(
                symbol=symbol,
                bucket_size=bucket_size,
                total_volume=0,
                bucket_count=len(volumes),
                point_of_control=None,
                high_volume_node=None,
                low_volume_node=None,
                value_area_low=None,
                value_area_high=None,
                latest_close=latest_close,
                latest_price_location="unavailable",
            )

        ranked = sorted(positive_volumes.items(), key=lambda item: (-item[1], item[0]))
        point_of_control = ranked[0][0]
        value_area_buckets = []
        accumulated_volume = 0
        required_volume = sum(positive_volumes.values()) * self.value_area_fraction
        for bucket, volume in ranked:
            value_area_buckets.append(bucket)
            accumulated_volume += volume
            if accumulated_volume >= required_volume:
                break
        value_area_low = min(value_area_buckets)
        value_area_high = max(value_area_buckets) + bucket_size
        return CandleVolumeProfile(
            symbol=symbol,
            bucket_size=bucket_size,
            total_volume=sum(positive_volumes.values()),
            bucket_count=len(volumes),
            point_of_control=point_of_control,
            high_volume_node=point_of_control,
            low_volume_node=min(
                positive_volumes,
                key=lambda bucket: (positive_volumes[bucket], bucket),
            ),
            value_area_low=value_area_low,
            value_area_high=value_area_high,
            latest_close=latest_close,
            latest_price_location=_price_location(latest_close, value_area_low, value_area_high),
        )


class CompletedSessionVolumeProfileRetention:
    def __init__(
        self,
        *,
        max_completed_sessions: int = 20,
        profile_calculator: CandleVolumeProfileCalculator | None = None,
    ) -> None:
        if max_completed_sessions <= 0:
            raise ValueError("Completed-session retention must be greater than zero.")
        self.max_completed_sessions = max_completed_sessions
        self.profile_calculator = profile_calculator or CandleVolumeProfileCalculator()

    def summarize(
        self,
        symbol: str,
        candles: list[OhlcCandle],
    ) -> SessionVolumeProfileHistory:
        grouped: dict[tuple[date, str | None], list[OhlcCandle]] = {}
        for candle in candles:
            key = (candle.interval_start.date(), candle.derivative_expiry)
            grouped.setdefault(key, []).append(candle)
        session_keys = sorted(grouped, key=lambda item: (item[0], item[1] or ""))
        completed_keys = session_keys[:-1][-self.max_completed_sessions :]
        completed_sessions = [
            CompletedSessionVolumeProfile(
                session_date=session_date,
                derivative_expiry=derivative_expiry,
                profile=self.profile_calculator.calculate(
                    symbol,
                    grouped[(session_date, derivative_expiry)],
                ),
            )
            for session_date, derivative_expiry in completed_keys
        ]
        return SessionVolumeProfileHistory(
            symbol=symbol,
            max_completed_sessions=self.max_completed_sessions,
            latest_session_excluded=bool(session_keys),
            expiry_transition_policy="partitioned_by_derivative_expiry",
            completed_sessions=completed_sessions,
            value_migration=_value_migration(completed_sessions),
        )


def _value_migration(sessions: list[CompletedSessionVolumeProfile]) -> str:
    if len(sessions) < 2:
        return "insufficient_completed_sessions"
    if sessions[-2].derivative_expiry != sessions[-1].derivative_expiry:
        return "expiry_transition_reset"
    previous = sessions[-2].profile.point_of_control
    latest = sessions[-1].profile.point_of_control
    if previous is None or latest is None:
        return "unavailable"
    if latest > previous:
        return "value_migrating_higher"
    if latest < previous:
        return "value_migrating_lower"
    return "value_unchanged"


def _price_location(
    latest_close: float | None,
    value_area_low: float,
    value_area_high: float,
) -> str:
    if latest_close is None:
        return "unavailable"
    if latest_close < value_area_low:
        return "below_value_area"
    if latest_close >= value_area_high:
        return "above_value_area"
    return "acceptance_inside_value_area"
