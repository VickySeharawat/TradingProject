from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from trading_ai.config import MarketDataConfig
from trading_ai.data_engine.instruments import ZerodhaInstrumentResolver, ZerodhaInstrumentStore
from trading_ai.models import MarketContext, OptionChainSnapshot, Strategy, TradeLeg, TradeRecommendation


class DynamicStrikeSelector:
    def __init__(
        self,
        resolver: ZerodhaInstrumentResolver | None = None,
        max_contract_distance: float = 500.0,
    ) -> None:
        self.resolver = resolver
        self.max_contract_distance = max_contract_distance

    @classmethod
    def from_market_data_config(cls, config: MarketDataConfig) -> DynamicStrikeSelector:
        if not config.instrument_file:
            return cls()

        instrument_file = Path(config.instrument_file)
        if not instrument_file.exists():
            return cls()

        return cls(ZerodhaInstrumentStore(instrument_file).load())

    def select(
        self,
        recommendation: TradeRecommendation,
        market_context: MarketContext,
    ) -> TradeRecommendation:
        if recommendation.strategy not in {Strategy.SHORT_STRANGLE, Strategy.OPTION_SELLING}:
            return recommendation

        option_chain = market_context.option_chain
        if option_chain is None:
            return recommendation

        rejected_reasons = list(recommendation.rejected_reasons)
        call_strike = self._choose_strike(option_chain, "CE")
        put_strike = self._choose_strike(option_chain, "PE")

        if call_strike is None:
            rejected_reasons.append("Dynamic strike selection failed: no OTM call OI found.")
        if put_strike is None:
            rejected_reasons.append("Dynamic strike selection failed: no OTM put OI found.")
        if rejected_reasons:
            return replace(recommendation, approved=False, rejected_reasons=rejected_reasons)

        try:
            call_strike = self._snap_to_available_contract(
                recommendation.symbol,
                call_strike,
                "CE",
            )
            put_strike = self._snap_to_available_contract(
                recommendation.symbol,
                put_strike,
                "PE",
            )
        except Exception as exc:
            rejected_reasons.append(f"Dynamic strike selection failed: {exc}")
            return replace(recommendation, approved=False, rejected_reasons=rejected_reasons)
        reasons = list(recommendation.reasons)
        reasons.append(
            "Dynamic strike selection chose "
            f"{call_strike:g} CE and {put_strike:g} PE using spot "
            f"{option_chain.spot_price:g}, max pain {option_chain.max_pain:g}, and option OI."
        )

        return replace(
            recommendation,
            legs=[
                TradeLeg(
                    symbol=f"{recommendation.symbol} {call_strike:g} CE",
                    side="SELL",
                    quantity=1,
                ),
                TradeLeg(
                    symbol=f"{recommendation.symbol} {put_strike:g} PE",
                    side="SELL",
                    quantity=1,
                ),
            ],
            reasons=reasons,
        )

    def _choose_strike(
        self,
        option_chain: OptionChainSnapshot,
        option_type: str,
    ) -> float | None:
        spot = option_chain.spot_price
        max_pain = option_chain.max_pain

        if option_type == "CE":
            boundary = max(spot, max_pain)
            oi_by_strike = option_chain.call_oi
            candidates = {strike: oi for strike, oi in oi_by_strike.items() if strike > boundary}
            if not candidates:
                candidates = {strike: oi for strike, oi in oi_by_strike.items() if strike > spot}
        else:
            boundary = min(spot, max_pain)
            oi_by_strike = option_chain.put_oi
            candidates = {strike: oi for strike, oi in oi_by_strike.items() if strike < boundary}
            if not candidates:
                candidates = {strike: oi for strike, oi in oi_by_strike.items() if strike < spot}

        if not candidates:
            return None

        return sorted(
            candidates,
            key=lambda strike: (
                candidates[strike],
                -abs(strike - spot),
                -abs(strike - max_pain),
            ),
            reverse=True,
        )[0]

    def _snap_to_available_contract(
        self,
        underlying: str,
        desired_strike: float,
        option_type: str,
    ) -> float:
        if self.resolver is None:
            return desired_strike

        instrument = self.resolver.nearest_option(
            underlying=underlying,
            strike=desired_strike,
            option_type=option_type,
            max_strike_distance=self.max_contract_distance,
        )
        return instrument.strike
