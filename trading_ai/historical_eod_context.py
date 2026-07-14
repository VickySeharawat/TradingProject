from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime

from trading_ai.data_engine.indian_market_data import JsonlOptionChainStore
from trading_ai.models import FeatureSet


@dataclass(frozen=True)
class HistoricalEodContext:
    observation_date: str
    history_count: int
    return_5d_pct: float | None
    pcr: float
    call_oi: int
    put_oi: int
    oi_balance_change: int | None
    regime: str


class HistoricalEodContextStore:
    def __init__(self, option_chain_file: str | None) -> None:
        self.rows = _rows(option_chain_file) if option_chain_file else {}

    def enrich(
        self,
        features: FeatureSet,
        *,
        timestamp: datetime,
    ) -> FeatureSet:
        context = self.latest(features.symbol, timestamp=timestamp)
        if context is None:
            return features
        return replace(
            features,
            historical_eod_available=True,
            historical_eod_date=context.observation_date,
            historical_eod_history_count=context.history_count,
            historical_eod_return_5d_pct=context.return_5d_pct,
            historical_eod_pcr=context.pcr,
            historical_eod_call_oi=context.call_oi,
            historical_eod_put_oi=context.put_oi,
            historical_eod_oi_balance_change=context.oi_balance_change,
            historical_eod_regime=context.regime,
        )

    def latest(
        self,
        symbol: str,
        *,
        timestamp: datetime,
    ) -> HistoricalEodContext | None:
        available = [
            row
            for row in self.rows.get(symbol, [])
            if row["date"] < timestamp.date().isoformat()
        ]
        if not available:
            return None
        current = available[-1]
        return_5d = (
            _pct(current["spot"], available[-6]["spot"])
            if len(available) >= 6
            else None
        )
        prior = available[-2] if len(available) >= 2 else None
        balance = current["put_oi"] - current["call_oi"]
        prior_balance = prior["put_oi"] - prior["call_oi"] if prior else None
        return HistoricalEodContext(
            observation_date=current["date"],
            history_count=len(available),
            return_5d_pct=return_5d,
            pcr=current["pcr"],
            call_oi=current["call_oi"],
            put_oi=current["put_oi"],
            oi_balance_change=balance - prior_balance if prior_balance is not None else None,
            regime=_regime(return_5d, current["pcr"]),
        )


def _rows(file_path: str) -> dict[str, list[dict]]:
    nearest = {}
    for capture in JsonlOptionChainStore(file_path).read_all():
        snapshot = capture.snapshot
        date_key = capture.captured_at.date().isoformat()
        key = (snapshot.underlying, date_key)
        previous = nearest.get(key)
        if previous is None or snapshot.expiry < previous.snapshot.expiry:
            nearest[key] = capture
    grouped: dict[str, list[dict]] = {}
    for (symbol, date_key), capture in nearest.items():
        snapshot = capture.snapshot
        grouped.setdefault(symbol, []).append(
            {
                "date": date_key,
                "spot": snapshot.spot_price,
                "pcr": snapshot.pcr,
                "call_oi": sum(snapshot.call_oi.values()),
                "put_oi": sum(snapshot.put_oi.values()),
            }
        )
    for rows in grouped.values():
        rows.sort(key=lambda row: row["date"])
    return grouped


def _regime(return_5d: float | None, pcr: float) -> str:
    if return_5d is not None and return_5d >= 1 and pcr >= 0.9:
        return "bullish_supportive"
    if return_5d is not None and return_5d <= -1 and pcr <= 1.1:
        return "bearish_supportive"
    return "mixed_or_warmup"


def _pct(later: float, earlier: float) -> float | None:
    return ((later - earlier) / earlier) * 100 if earlier else None
