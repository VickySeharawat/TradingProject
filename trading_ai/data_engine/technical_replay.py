from __future__ import annotations

from dataclasses import asdict
from typing import Any

from trading_ai.data_engine.indian_market_data import OhlcCandle
from trading_ai.data_engine.technicals import TechnicalIndicatorHistory, TechnicalIndicators
from trading_ai.data_engine.volume_profile import (
    CandleVolumeProfileCalculator,
    CompletedSessionVolumeProfileRetention,
)
from trading_ai.models import MarketSnapshot


class CandleTechnicalReplayValidator:
    def __init__(
        self,
        *,
        minimum_candles: int = 35,
        volume_profile_bucket_sizes: dict[str, float] | None = None,
    ) -> None:
        self.minimum_candles = minimum_candles
        self.volume_profile = CandleVolumeProfileCalculator(
            bucket_sizes=volume_profile_bucket_sizes
        )
        self.session_volume_profiles = CompletedSessionVolumeProfileRetention(
            profile_calculator=self.volume_profile
        )

    def validate(self, candles: list[OhlcCandle]) -> dict[str, Any]:
        grouped: dict[str, list[OhlcCandle]] = {}
        for candle in candles:
            grouped.setdefault(candle.symbol, []).append(candle)
        return {
            "symbols": {
                symbol: self._validate_symbol(symbol, rows)
                for symbol, rows in sorted(grouped.items())
            }
        }

    def _validate_symbol(self, symbol: str, rows: list[OhlcCandle]) -> dict[str, Any]:
        ordered_rows = sorted(rows, key=lambda candle: candle.interval_start)
        interval_keys = [
            (candle.interval_start, candle.interval_seconds)
            for candle in ordered_rows
        ]
        duplicate_intervals = len(interval_keys) - len(set(interval_keys))
        interval_seconds = sorted({candle.interval_seconds for candle in rows})
        first_pass = self._replay(ordered_rows)
        second_pass = self._replay(ordered_rows)
        latest = first_pass[-1] if first_pass else None
        ready = self._readiness(latest)
        volume_profile = self.volume_profile.calculate(symbol, ordered_rows)
        session_volume_profiles = self.session_volume_profiles.summarize(symbol, ordered_rows)
        promotion_blockers = []
        if len(rows) < self.minimum_candles:
            promotion_blockers.append(
                f"requires at least {self.minimum_candles} completed candles"
            )
        if duplicate_intervals:
            promotion_blockers.append("duplicate candle intervals detected")
        if len(interval_seconds) > 1:
            promotion_blockers.append("mixed candle intervals detected")
        if first_pass != second_pass:
            promotion_blockers.append("technical replay is not deterministic")
        if not all(ready.values()):
            promotion_blockers.append("technical indicators are not fully warmed")
        return {
            "symbol": symbol,
            "candle_count": len(rows),
            "ordered_input": rows == ordered_rows,
            "duplicate_intervals": duplicate_intervals,
            "interval_seconds": interval_seconds,
            "mixed_intervals": len(interval_seconds) > 1,
            "deterministic": first_pass == second_pass,
            "latest": asdict(latest) if latest is not None else None,
            "volume_profile": volume_profile.to_dict(),
            "session_volume_profiles": session_volume_profiles.to_dict(),
            "ready_indicators": ready,
            "fully_warmed": all(ready.values()),
            "promotion_ready": not promotion_blockers,
            "promotion_blockers": promotion_blockers,
        }

    @staticmethod
    def _replay(rows: list[OhlcCandle]) -> list[TechnicalIndicators]:
        history = TechnicalIndicatorHistory()
        return [history.update(_snapshot(candle)) for candle in rows]

    @staticmethod
    def _readiness(latest: TechnicalIndicators | None) -> dict[str, bool]:
        if latest is None:
            return {
                "ema": False,
                "rsi": False,
                "macd": False,
                "atr": False,
                "supertrend": False,
            }
        return {
            "ema": latest.ema_fast is not None and latest.ema_slow is not None,
            "rsi": latest.rsi is not None,
            "macd": latest.macd is not None and latest.macd_signal is not None,
            "atr": latest.atr is not None,
            "supertrend": latest.supertrend is not None,
        }


def _snapshot(candle: OhlcCandle) -> MarketSnapshot:
    return MarketSnapshot(
        symbol=candle.symbol,
        timestamp=candle.interval_start,
        last_price=candle.close,
        open=candle.open,
        high=candle.high,
        low=candle.low,
        close=candle.close,
        volume=candle.volume_delta,
        vwap=candle.vwap,
        oi=candle.oi,
        regime_hint="candle_replay",
    )
