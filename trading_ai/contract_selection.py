from __future__ import annotations

from dataclasses import replace
from pathlib import Path
import re

from trading_ai.config import MarketDataConfig
from trading_ai.data_engine.instruments import ZerodhaInstrumentResolver, ZerodhaInstrumentStore
from trading_ai.models import Strategy, TradeLeg, TradeRecommendation


class ZerodhaContractSelector:
    def __init__(
        self,
        resolver: ZerodhaInstrumentResolver | None,
        max_option_strike_distance: float = 500.0,
    ) -> None:
        self.resolver = resolver
        self.max_option_strike_distance = max_option_strike_distance

    @classmethod
    def from_market_data_config(cls, config: MarketDataConfig) -> ZerodhaContractSelector:
        if not config.instrument_file:
            return cls(None)

        instrument_file = Path(config.instrument_file)
        if not instrument_file.exists():
            return cls(None)

        return cls(ZerodhaInstrumentStore(instrument_file).load())

    def select(self, recommendation: TradeRecommendation) -> TradeRecommendation:
        if self.resolver is None or not recommendation.legs:
            return recommendation

        selected_legs: list[TradeLeg] = []
        rejected_reasons = list(recommendation.rejected_reasons)

        for leg in recommendation.legs:
            try:
                selected_legs.append(self._select_leg(recommendation, leg))
            except Exception as exc:
                rejected_reasons.append(f"Contract selection failed for {leg.symbol}: {exc}")

        if rejected_reasons:
            return replace(
                recommendation,
                approved=False,
                rejected_reasons=rejected_reasons,
            )

        return replace(recommendation, legs=selected_legs)

    def _select_leg(
        self,
        recommendation: TradeRecommendation,
        leg: TradeLeg,
    ) -> TradeLeg:
        if recommendation.strategy == Strategy.FUTURES_MOMENTUM:
            instrument_key = self.resolver.resolve_future(recommendation.symbol)
            return replace(leg, symbol=instrument_key)

        if recommendation.strategy in {
            Strategy.SHORT_STRANGLE,
            Strategy.OPTION_SELLING,
            Strategy.BULL_PUT_SPREAD,
            Strategy.BEAR_CALL_SPREAD,
        }:
            strike, option_type = _parse_option_leg(leg.symbol)
            instrument_key = self.resolver.resolve_nearest_option(
                recommendation.symbol,
                strike=strike,
                option_type=option_type,
                max_strike_distance=self.max_option_strike_distance,
            )
            return replace(leg, symbol=instrument_key)

        return leg


def _parse_option_leg(symbol: str) -> tuple[float, str]:
    match = re.search(r"(?P<strike>\d+(?:\.\d+)?)\s*(?P<option_type>CE|PE)$", symbol)
    if not match:
        raise ValueError("Expected option leg format ending with strike and CE/PE.")
    return float(match.group("strike")), match.group("option_type")
