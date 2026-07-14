"""Backtest validation boundary for the Strategy Builder revamp."""

from trading_ai.strategy_builder.backtester import (
    BacktestTrade,
    chronological_split,
    frames_from_candles,
    run_backtest,
    run_candle_backtest,
)

__all__ = [
    "BacktestTrade",
    "chronological_split",
    "frames_from_candles",
    "run_backtest",
    "run_candle_backtest",
]
