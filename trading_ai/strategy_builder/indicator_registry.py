from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from trading_ai.models import FeatureSet
from trading_ai.strategy_profile import INDICATORS, score_strategy_indicator


@dataclass(frozen=True)
class IndicatorDefinition:
    id: str
    label: str
    category: str
    input_source: str
    output_type: str
    operators: tuple[str, ...]
    default_params: dict[str, Any]
    warmup_formula: str
    implemented: bool = True
    runtime_scope: str = "live_and_backtest"

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["operators"] = list(self.operators)
        return payload


class IndicatorRegistry:
    def __init__(self) -> None:
        directional = ("is_bullish", "is_bearish")
        self._definitions = {
            "vwap": IndicatorDefinition("vwap", "VWAP relation", "trend", "ohlcv", "direction", directional, {"mode": "session"}, "available session volume"),
            "ema_9_21": IndicatorDefinition("ema_9_21", "EMA 9 / 21", "trend", "ohlcv", "direction", directional, {"fast": 9, "slow": 21}, "max(fast, slow) * 4"),
            "ema_fast_slow": IndicatorDefinition("ema_fast_slow", "EMA fast / slow", "trend", "ohlcv", "direction", directional, {"fast": 9, "slow": 21}, "max(fast, slow) * 4"),
            "supertrend": IndicatorDefinition("supertrend", "SuperTrend", "trend", "ohlcv", "direction", directional, {"atr_period": 10, "multiplier": 3}, "atr_period * 6"),
            "macd": IndicatorDefinition("macd", "MACD", "momentum", "ohlcv", "direction", directional, {"fast": 12, "slow": 26, "signal": 9}, "slow * 5"),
            "rsi": IndicatorDefinition("rsi", "RSI", "momentum", "ohlcv", "direction", directional, {"period": 14}, "period * 5"),
            "cpr": IndicatorDefinition("cpr", "Central Pivot Range", "support_resistance", "ohlcv", "direction", directional, {}, "previous completed session"),
            "range_breakout": IndicatorDefinition("range_breakout", "Range breakout", "price_action", "ohlcv", "direction", directional, {"lookback": 20}, "lookback + 2"),
            "hh_ll_structure": IndicatorDefinition("hh_ll_structure", "HH/LL structure", "price_action", "ohlcv", "direction", directional, {"lookback": 6}, "lookback * 2"),
            "order_block_retest": IndicatorDefinition("order_block_retest", "Order block retest", "price_action", "ohlcv", "direction", directional, {"lookback": 12, "impulse_multiplier": 1.5}, "lookback + 1", True, "backtest"),
            "order_block_invalidation": IndicatorDefinition("order_block_invalidation", "Order block invalidation", "price_action", "ohlcv", "direction", directional, {"lookback": 12, "impulse_multiplier": 1.5}, "lookback + 1", True, "backtest"),
            "atr": IndicatorDefinition("atr", "Average True Range", "volatility", "ohlcv", "numeric", (">", ">=", "<", "<=", "between"), {"period": 14}, "period * 5"),
            "relative_volume": IndicatorDefinition("relative_volume", "Relative volume", "volume", "ohlcv", "numeric", (">", ">=", "<", "<=", "between"), {"lookback": 20}, "lookback + 1", True, "backtest"),
            "volume_spike": IndicatorDefinition("volume_spike", "Volume spike", "volume", "ohlcv", "direction", directional, {"lookback": 20, "threshold": 1.5}, "lookback + 1", True, "backtest"),
            "bollinger_bands": IndicatorDefinition("bollinger_bands", "Bollinger Bands", "volatility", "ohlcv", "numeric", (">", "<", "between"), {"period": 20, "deviation": 2}, "period * 4", True, "backtest"),
            "stochastic": IndicatorDefinition("stochastic", "Stochastic", "momentum", "ohlcv", "numeric", (">", ">=", "<", "<=", "between"), {"period": 14}, "period * 4", True, "backtest"),
            "adx": IndicatorDefinition("adx", "ADX / DMI", "trend", "ohlcv", "numeric", (">", ">=", "<", "<="), {"period": 14}, "period * 6", True, "backtest"),
            "orderbook_imbalance": IndicatorDefinition("orderbook_imbalance", "Orderbook imbalance", "microstructure", "orderbook", "numeric", (">", ">=", "<", "<=", "between"), {"levels": 5}, "live L2 snapshot"),
            "funding_rate": IndicatorDefinition("funding_rate", "Funding rate", "delta", "ticker", "numeric", (">", ">=", "<", "<=", "between"), {}, "live ticker"),
            "open_interest_change": IndicatorDefinition("open_interest_change", "Open interest change", "delta", "ticker", "numeric", (">", ">=", "<", "<=", "between"), {"lookback": 5}, "lookback observations"),
        }
        if not set(INDICATORS).issubset(self._definitions):
            raise RuntimeError("Strategy profile indicators must exist in the registry.")

    def definitions(self, *, implemented_only: bool = False) -> list[dict[str, Any]]:
        return [
            definition.to_dict()
            for definition in self._definitions.values()
            if definition.implemented or not implemented_only
        ]

    def get(self, indicator_id: str) -> IndicatorDefinition:
        try:
            return self._definitions[indicator_id]
        except KeyError as exc:
            raise ValueError(f"Unknown indicator: {indicator_id}.") from exc

    def evaluate(
        self,
        indicator_id: str,
        *,
        timeframe: str,
        features: FeatureSet,
    ) -> dict[str, Any]:
        definition = self.get(indicator_id)
        if not definition.implemented:
            return {
                "indicator": indicator_id,
                "timeframe": timeframe,
                "available": False,
                "direction": "unavailable",
                "score": 0.0,
                "reason": f"{definition.label} is registered but not implemented.",
                "is_stale": False,
            }
        if definition.runtime_scope == "backtest":
            return {
                "indicator": indicator_id,
                "timeframe": timeframe,
                "available": False,
                "score": 0.0,
                "reason": f"{definition.label} requires completed candle-series runtime.",
                "is_stale": False,
            }
        if timeframe not in {"1m", "5m", "15m"}:
            return {
                "indicator": indicator_id,
                "timeframe": timeframe,
                "available": False,
                "score": 0.0,
                "reason": f"Live {timeframe} feature contract is unavailable.",
                "is_stale": False,
            }
        numeric_value = _numeric_feature_value(indicator_id, timeframe, features)
        if indicator_id in {"atr", "orderbook_imbalance", "funding_rate", "open_interest_change"}:
            if numeric_value is None:
                return {
                    "indicator": indicator_id,
                    "timeframe": timeframe,
                    "available": False,
                    "value": None,
                    "score": 0.0,
                    "reason": f"{definition.label} data unavailable.",
                    "is_stale": False,
                }
            return {
                "indicator": indicator_id,
                "timeframe": timeframe,
                "available": True,
                "value": float(numeric_value),
                "score": 1.0,
                "reason": f"{indicator_id}={float(numeric_value):.6f}",
                "is_stale": False,
            }
        score = score_strategy_indicator(timeframe, indicator_id, features)
        return asdict(score) | {"is_stale": False}


def _numeric_feature_value(
    indicator_id: str,
    timeframe: str,
    features: FeatureSet,
) -> float | None:
    if indicator_id == "atr":
        if timeframe == "5m":
            return features.technical_5m.atr
        if timeframe == "15m":
            return features.technical_15m.atr
        return features.atr
    if indicator_id == "orderbook_imbalance":
        return features.order_book_imbalance
    if indicator_id == "funding_rate":
        return features.crypto_funding_rate
    if indicator_id == "open_interest_change":
        return features.crypto_oi_change
    return None
