from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

from trading_ai.models import MarketSnapshot


@dataclass(frozen=True)
class TechnicalIndicators:
    history_count: int
    previous_close: float | None
    ema_9: float | None
    ema_21: float | None
    ema_44: float | None
    ema_fast: float | None
    ema_slow: float | None
    previous_ema_fast: float | None
    previous_ema_slow: float | None
    rsi: float | None
    previous_rsi: float | None
    macd: float | None
    macd_signal: float | None
    previous_macd: float | None
    previous_macd_signal: float | None
    atr: float | None
    cpr_pivot: float | None
    cpr_bottom_central: float | None
    cpr_top_central: float | None
    supertrend: float | None
    supertrend_direction: str


@dataclass(frozen=True)
class PricePatternContext:
    history_count: int
    prior_range_high: float | None
    prior_range_low: float | None
    range_breakout: str
    confirmed_fractal: str


@dataclass(frozen=True)
class _SessionOhlc:
    latest_timestamp: datetime
    high: float
    low: float
    close: float


class TechnicalIndicatorHistory:
    def __init__(
        self,
        *,
        history_limit: int = 200,
        ema_fast_period: int = 12,
        ema_slow_period: int = 26,
        rsi_period: int = 14,
        macd_signal_period: int = 9,
        atr_period: int = 14,
    ) -> None:
        if history_limit < ema_slow_period + macd_signal_period:
            raise ValueError("Technical history limit is too small for MACD signal calculation.")
        self.history_limit = history_limit
        self.ema_fast_period = ema_fast_period
        self.ema_slow_period = ema_slow_period
        self.rsi_period = rsi_period
        self.macd_signal_period = macd_signal_period
        self.atr_period = atr_period
        self._snapshots: dict[str, list[MarketSnapshot]] = {}
        self._sessions: dict[str, dict[date, _SessionOhlc]] = {}

    def update(self, snapshot: MarketSnapshot) -> TechnicalIndicators:
        rows = [
            row
            for row in self._snapshots.get(snapshot.symbol, [])
            if row.timestamp != snapshot.timestamp
        ]
        rows.append(snapshot)
        rows.sort(key=lambda row: row.timestamp)
        rows = rows[-self.history_limit :]
        self._snapshots[snapshot.symbol] = rows
        self._update_session(snapshot)
        return self._calculate(snapshot.symbol, snapshot)

    def latest(
        self,
        symbol: str,
        *,
        as_of: MarketSnapshot | None = None,
    ) -> TechnicalIndicators:
        rows = self._snapshots.get(symbol, [])
        if not rows:
            return TechnicalIndicators(
                history_count=0,
                previous_close=None,
                ema_9=None,
                ema_21=None,
                ema_44=None,
                ema_fast=None,
                ema_slow=None,
                previous_ema_fast=None,
                previous_ema_slow=None,
                rsi=None,
                previous_rsi=None,
                macd=None,
                macd_signal=None,
                previous_macd=None,
                previous_macd_signal=None,
                atr=None,
                cpr_pivot=None,
                cpr_bottom_central=None,
                cpr_top_central=None,
                supertrend=None,
                supertrend_direction="unknown",
            )
        return self._calculate(symbol, as_of or rows[-1])

    def _calculate(
        self,
        symbol: str,
        snapshot: MarketSnapshot,
    ) -> TechnicalIndicators:
        rows = self._snapshots[symbol]
        closes = [row.close for row in rows]
        ema_9_series = _ema_series(closes, 9)
        ema_21_series = _ema_series(closes, 21)
        ema_44_series = _ema_series(closes, 44)
        ema_fast_series = _ema_series(closes, self.ema_fast_period)
        ema_slow_series = _ema_series(closes, self.ema_slow_period)
        macd_values = [
            fast - slow
            for fast, slow in zip(ema_fast_series, ema_slow_series)
            if fast is not None and slow is not None
        ]
        macd_signal_values = _ema_series(macd_values, self.macd_signal_period)
        cpr = self._prior_session_cpr(symbol, snapshot.timestamp.date())
        supertrend = _supertrend(rows)
        return TechnicalIndicators(
            history_count=len(rows),
            previous_close=closes[-2] if len(closes) >= 2 else None,
            ema_9=ema_9_series[-1],
            ema_21=ema_21_series[-1],
            ema_44=ema_44_series[-1],
            ema_fast=ema_fast_series[-1],
            ema_slow=ema_slow_series[-1],
            previous_ema_fast=ema_fast_series[-2] if len(ema_fast_series) >= 2 else None,
            previous_ema_slow=ema_slow_series[-2] if len(ema_slow_series) >= 2 else None,
            rsi=_rsi(closes, self.rsi_period),
            previous_rsi=_rsi(closes[:-1], self.rsi_period),
            macd=macd_values[-1] if macd_values else None,
            macd_signal=macd_signal_values[-1] if macd_signal_values else None,
            previous_macd=macd_values[-2] if len(macd_values) >= 2 else None,
            previous_macd_signal=(
                macd_signal_values[-2] if len(macd_signal_values) >= 2 else None
            ),
            atr=_atr(rows, self.atr_period),
            cpr_pivot=cpr[0] if cpr else None,
            cpr_bottom_central=cpr[1] if cpr else None,
            cpr_top_central=cpr[2] if cpr else None,
            supertrend=supertrend,
            supertrend_direction=(
                "bullish"
                if supertrend is not None and snapshot.close > supertrend
                else "bearish"
                if supertrend is not None
                else "unknown"
            ),
        )

    def price_pattern_context(
        self,
        symbol: str,
        *,
        range_lookback: int = 10,
    ) -> PricePatternContext:
        rows = self._snapshots.get(symbol, [])
        prior = rows[-(range_lookback + 1):-1]
        prior_high = max((row.high for row in prior), default=None)
        prior_low = min((row.low for row in prior), default=None)
        latest = rows[-1] if rows else None
        breakout = (
            "bullish_range_breakout"
            if latest and prior_high is not None and latest.close > prior_high
            else "bearish_range_breakout"
            if latest and prior_low is not None and latest.close < prior_low
            else "inside_prior_range"
            if prior
            else "history_warmup"
        )
        fractal = "none"
        if len(rows) >= 5:
            window = rows[-5:]
            center = window[2]
            if center.high > max(row.high for index, row in enumerate(window) if index != 2):
                fractal = "confirmed_swing_high"
            elif center.low < min(row.low for index, row in enumerate(window) if index != 2):
                fractal = "confirmed_swing_low"
        return PricePatternContext(
            history_count=len(rows),
            prior_range_high=prior_high,
            prior_range_low=prior_low,
            range_breakout=breakout,
            confirmed_fractal=fractal,
        )

    def _update_session(self, snapshot: MarketSnapshot) -> None:
        sessions = self._sessions.setdefault(snapshot.symbol, {})
        session_date = snapshot.timestamp.date()
        existing = sessions.get(session_date)
        sessions[session_date] = _SessionOhlc(
            latest_timestamp=max(existing.latest_timestamp, snapshot.timestamp) if existing else snapshot.timestamp,
            high=max(existing.high, snapshot.high) if existing else snapshot.high,
            low=min(existing.low, snapshot.low) if existing else snapshot.low,
            close=(
                snapshot.close
                if existing is None or snapshot.timestamp >= existing.latest_timestamp
                else existing.close
            ),
        )
        for old_date in sorted(sessions)[:-2]:
            del sessions[old_date]

    def _prior_session_cpr(
        self,
        symbol: str,
        current_date: date,
    ) -> tuple[float, float, float] | None:
        sessions = self._sessions[symbol]
        prior_dates = [session_date for session_date in sessions if session_date < current_date]
        if not prior_dates:
            return None
        prior = sessions[max(prior_dates)]
        pivot = (prior.high + prior.low + prior.close) / 3
        bottom = (prior.high + prior.low) / 2
        top = (2 * pivot) - bottom
        return pivot, min(bottom, top), max(bottom, top)


def _ema_series(values: list[float], period: int) -> list[float | None]:
    if period <= 0:
        raise ValueError("EMA period must be greater than zero.")
    series: list[float | None] = []
    ema = None
    multiplier = 2 / (period + 1)
    for index, value in enumerate(values):
        if index < period - 1:
            series.append(None)
            continue
        if ema is None:
            ema = sum(values[:period]) / period
        else:
            ema = ((value - ema) * multiplier) + ema
        series.append(ema)
    return series


def _rsi(closes: list[float], period: int) -> float | None:
    if len(closes) < period + 1:
        return None
    changes = [
        current - previous
        for previous, current in zip(closes[-(period + 1) : -1], closes[-period:])
    ]
    average_gain = sum(max(change, 0) for change in changes) / period
    average_loss = sum(max(-change, 0) for change in changes) / period
    if average_gain == 0 and average_loss == 0:
        return 50.0
    if average_loss == 0:
        return 100.0
    relative_strength = average_gain / average_loss
    return 100 - (100 / (1 + relative_strength))


def _atr(rows: list[MarketSnapshot], period: int) -> float | None:
    if len(rows) < period + 1:
        return None
    true_ranges = []
    for previous, current in zip(rows[-(period + 1) : -1], rows[-period:]):
        true_ranges.append(
            max(
                current.high - current.low,
                abs(current.high - previous.close),
                abs(current.low - previous.close),
            )
        )
    return sum(true_ranges) / period


def _supertrend(
    rows: list[MarketSnapshot],
    *,
    period: int = 10,
    multiplier: float = 3.0,
) -> float | None:
    if len(rows) < period:
        return None
    true_ranges = [rows[0].high - rows[0].low]
    for previous, current in zip(rows[:-1], rows[1:]):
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
    for index, row in enumerate(rows):
        if index < period - 1:
            continue
        atr = sum(true_ranges[index - period + 1 : index + 1]) / period
        midpoint = (row.high + row.low) / 2
        basic_upper = midpoint + (multiplier * atr)
        basic_lower = midpoint - (multiplier * atr)
        if final_upper is None or final_lower is None or supertrend is None:
            final_upper = basic_upper
            final_lower = basic_lower
            supertrend = final_upper if row.close <= final_upper else final_lower
            continue
        previous = rows[index - 1]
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
