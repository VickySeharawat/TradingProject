from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from math import erf, exp, log, sqrt

from trading_ai.models import MarketContext, OptionChainSnapshot


class OptionImpliedVolatilityCalculator:
    def __init__(self, *, risk_free_rate: float = 0.06) -> None:
        self.risk_free_rate = risk_free_rate

    def enrich(self, context: MarketContext) -> MarketContext:
        chain = context.option_chain
        if chain is None or chain.spot_price <= 0:
            return context
        expiry = _expiry_date(chain.expiry)
        if expiry is None:
            return context
        days = (expiry.date() - context.snapshot.timestamp.date()).days
        if days < 0:
            return context
        time_to_expiry = max(days, 1) / 365
        call_iv = self._iv_map(chain, time_to_expiry=time_to_expiry, is_call=True)
        put_iv = self._iv_map(chain, time_to_expiry=time_to_expiry, is_call=False)
        if call_iv == chain.call_iv and put_iv == chain.put_iv:
            return context
        return replace(context, option_chain=replace(chain, call_iv=call_iv, put_iv=put_iv))

    def _iv_map(
        self,
        chain: OptionChainSnapshot,
        *,
        time_to_expiry: float,
        is_call: bool,
    ) -> dict[float, float]:
        existing = dict(chain.call_iv if is_call else chain.put_iv)
        ltps = chain.call_ltp if is_call else chain.put_ltp
        bids = chain.call_best_bid if is_call else chain.put_best_bid
        asks = chain.call_best_ask if is_call else chain.put_best_ask
        for strike in set(ltps) | set(bids) | set(asks):
            if existing.get(strike, 0) > 0:
                continue
            premium = _premium(strike, ltps=ltps, bids=bids, asks=asks)
            if premium is None:
                continue
            iv = self.solve(
                spot=chain.spot_price,
                strike=strike,
                premium=premium,
                time_to_expiry=time_to_expiry,
                is_call=is_call,
            )
            if iv is not None:
                existing[strike] = iv * 100
        return existing

    def solve(
        self,
        *,
        spot: float,
        strike: float,
        premium: float,
        time_to_expiry: float,
        is_call: bool,
    ) -> float | None:
        if min(spot, strike, premium, time_to_expiry) <= 0:
            return None
        discount = exp(-self.risk_free_rate * time_to_expiry)
        forward = spot / discount
        lower_bound = discount * max(
            forward - strike if is_call else strike - forward,
            0,
        )
        upper_bound = discount * (forward if is_call else strike)
        if premium < lower_bound or premium >= upper_bound:
            return None

        low, high = 0.0001, 5.0
        if self._price(forward, strike, high, time_to_expiry, discount, is_call) < premium:
            return None
        for _ in range(100):
            mid = (low + high) / 2
            price = self._price(forward, strike, mid, time_to_expiry, discount, is_call)
            if abs(price - premium) <= 1e-7:
                return mid
            if price < premium:
                low = mid
            else:
                high = mid
        return (low + high) / 2

    @staticmethod
    def _price(
        forward: float,
        strike: float,
        volatility: float,
        time_to_expiry: float,
        discount: float,
        is_call: bool,
    ) -> float:
        volatility_time = volatility * sqrt(time_to_expiry)
        d1 = (log(forward / strike) + 0.5 * volatility**2 * time_to_expiry) / volatility_time
        d2 = d1 - volatility_time
        if is_call:
            return discount * (forward * _cdf(d1) - strike * _cdf(d2))
        return discount * (strike * _cdf(-d2) - forward * _cdf(-d1))


def _premium(
    strike: float,
    *,
    ltps: dict[float, float],
    bids: dict[float, float],
    asks: dict[float, float],
) -> float | None:
    bid = bids.get(strike)
    ask = asks.get(strike)
    if bid is not None and ask is not None and bid > 0 and ask >= bid:
        return (bid + ask) / 2
    ltp = ltps.get(strike)
    return ltp if ltp is not None and ltp > 0 else None


def _cdf(value: float) -> float:
    return (1 + erf(value / sqrt(2))) / 2


def _expiry_date(expiry: str) -> datetime | None:
    for date_format in ("%Y-%m-%d", "%d%b%Y", "%d-%b-%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(expiry, date_format)
        except ValueError:
            continue
    return None
