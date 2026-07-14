from __future__ import annotations

from datetime import timedelta, timezone
from typing import Any

from trading_ai.data_engine.indian_market_data import OhlcCandle
from trading_ai.strategy_builder.dynamic_indicators import evaluate_candle_indicator, resample_completed
from trading_ai.strategy_builder.evidence import (
    enrich_candle_evidence,
    estimate_required_warmup,
    normalize_rule_evidence,
)


class IndicatorEngine:
    """Completed-candle indicator runtime for Strategy Builder rules."""

    def evaluate(
        self,
        rule: dict[str, Any],
        *,
        candle_store: Any | None = None,
        candles: list[OhlcCandle] | None = None,
        market_snapshot: Any | None = None,
        symbol: str | None = None,
    ) -> dict[str, Any]:
        timeframe = str(rule.get("timeframe") or "1m")
        resolved_symbol = str(symbol or rule.get("symbol") or getattr(market_snapshot, "symbol", "") or "")
        rows = self._resolve_candles(candles=candles, candle_store=candle_store, symbol=resolved_symbol)
        if rows and not resolved_symbol:
            resolved_symbol = str(rows[-1].symbol)
        try:
            series = resample_completed(rows, timeframe)
        except ValueError as exc:
            return normalize_rule_evidence(
                {
                    "indicator": str(rule.get("indicator") or ""),
                    "timeframe": timeframe,
                    "available": False,
                    "reason": str(exc),
                    "is_stale": False,
                },
                rule=rule,
                symbol=resolved_symbol or None,
            )
        dynamic = self.evaluate_rule(rule, series)
        candle_open_time = series[-1].interval_start.isoformat() if series else None
        candle_close_time = None
        if series:
            close_time = series[-1].interval_start + timedelta(seconds=series[-1].interval_seconds)
            candle_close_time = (
                close_time.astimezone(timezone.utc)
                if close_time.tzinfo
                else close_time.replace(tzinfo=timezone.utc)
            ).replace(microsecond=0).isoformat()
        if dynamic is None:
            dynamic = {
                "indicator": str(rule.get("indicator") or ""),
                "timeframe": timeframe,
                "available": False,
                "reason": "No completed-candle runtime is registered for this indicator.",
                "is_stale": False,
                "runtime": "unsupported_candle_indicator",
            }
        return normalize_rule_evidence(
            enrich_candle_evidence(
                dynamic,
                rule=rule,
                symbol=resolved_symbol or None,
                candle_open_time=candle_open_time,
                candle_close_time=candle_close_time,
                required_warmup=estimate_required_warmup(str(rule.get("indicator") or ""), rule.get("params") or {}),
                available_candles=len(series),
            ),
            rule=rule,
            symbol=resolved_symbol or None,
        )

    def evaluate_rule(
        self,
        rule: dict[str, Any],
        candles: list[OhlcCandle],
    ) -> dict[str, Any] | None:
        return evaluate_candle_indicator(
            str(rule.get("indicator") or ""),
            rule.get("params") or {},
            candles,
        )

    @staticmethod
    def _resolve_candles(
        *,
        candles: list[OhlcCandle] | None,
        candle_store: Any | None,
        symbol: str,
    ) -> list[OhlcCandle]:
        if candles is not None:
            rows = list(candles)
        elif candle_store is not None and hasattr(candle_store, "read_symbol") and symbol:
            rows = list(candle_store.read_symbol(symbol))
        elif candle_store is not None and hasattr(candle_store, "read_all"):
            rows = [
                row for row in candle_store.read_all()
                if not symbol or str(getattr(row, "symbol", "")) == symbol
            ]
        else:
            rows = []
        rows.sort(key=lambda row: row.interval_start)
        return rows
