from __future__ import annotations

import csv
from dataclasses import asdict, dataclass, replace
from datetime import date
import json
from pathlib import Path

from trading_ai.crypto_candle_capture import JsonlCryptoCandleStore
from trading_ai.data_engine.indian_market_data import JsonlOhlcCandleStore


@dataclass(frozen=True)
class CorporateAction:
    symbol: str
    ex_date: date
    action_type: str
    adjustment_factor: float


@dataclass(frozen=True)
class CorporateActionAdjustmentReport:
    actions: int
    candles: int
    adjusted_candles: int
    output_file: str


def adjust_equity_candles(
    *,
    candle_file: str,
    action_file: str,
    output_file: str,
) -> CorporateActionAdjustmentReport:
    actions = _read_actions(action_file)
    candles = JsonlOhlcCandleStore(candle_file).read_all()
    adjusted = []
    adjusted_count = 0
    for candle in candles:
        factor = 1.0
        for action in actions:
            if action.symbol == candle.symbol and candle.interval_start.date() < action.ex_date:
                factor *= action.adjustment_factor
        if factor != 1.0:
            adjusted_count += 1
        adjusted.append(
            replace(
                candle,
                open=candle.open * factor,
                high=candle.high * factor,
                low=candle.low * factor,
                close=candle.close * factor,
                vwap=candle.vwap * factor,
                volume_delta=round(candle.volume_delta / factor) if factor else candle.volume_delta,
            )
        )
    JsonlCryptoCandleStore(output_file).replace(adjusted)
    return CorporateActionAdjustmentReport(
        actions=len(actions),
        candles=len(candles),
        adjusted_candles=adjusted_count,
        output_file=output_file,
    )


def _read_actions(file_path: str) -> list[CorporateAction]:
    actions = []
    with Path(file_path).open("r", encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        required = {"symbol", "ex_date", "action_type", "adjustment_factor"}
        if not required.issubset(reader.fieldnames or []):
            raise ValueError("Corporate-action CSV requires: " + ", ".join(sorted(required)))
        for row in reader:
            factor = float(row["adjustment_factor"])
            if factor <= 0:
                raise ValueError("Corporate-action adjustment factor must be positive.")
            actions.append(
                CorporateAction(
                    symbol=row["symbol"].strip().upper(),
                    ex_date=date.fromisoformat(row["ex_date"]),
                    action_type=row["action_type"].strip(),
                    adjustment_factor=factor,
                )
            )
    return actions
