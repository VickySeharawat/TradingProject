from __future__ import annotations

from dataclasses import replace
import re
from typing import Protocol

from trading_ai.models import TradeLeg, TradeRecommendation


class EntryPriceProvider(Protocol):
    def get_latest_context(self, symbol: str):
        """Return a market context with a latest snapshot for symbol."""


class PaperEntryPricer:
    def __init__(self, market_data_provider: EntryPriceProvider) -> None:
        self.market_data_provider = market_data_provider

    def price(self, recommendation: TradeRecommendation) -> TradeRecommendation:
        if not recommendation.approved:
            return recommendation

        priced_legs = [
            self._price_leg(leg, recommendation.symbol)
            for leg in recommendation.legs
        ]
        return replace(recommendation, legs=priced_legs)

    def _price_leg(self, leg: TradeLeg, underlying_symbol: str) -> TradeLeg:
        if leg.entry_price is not None:
            return leg

        entry_price = self._latest_price(leg.symbol)
        if entry_price is None and not _looks_like_option_symbol(leg.symbol):
            entry_price = self._latest_price(underlying_symbol)

        return replace(leg, entry_price=entry_price)

    def _latest_price(self, symbol: str) -> float | None:
        try:
            return float(self.market_data_provider.get_latest_context(symbol).snapshot.last_price)
        except Exception:
            return None


def _looks_like_option_symbol(symbol: str) -> bool:
    return re.search(r"\d+(?:\.\d+)?\s*(CE|PE)$", symbol) is not None
