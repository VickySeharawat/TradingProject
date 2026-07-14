from __future__ import annotations

from datetime import datetime
from math import erf, exp, log, pi, sqrt

from trading_ai.models import AtmOptionGreeks, MarketContext, OptionGreeks


class BlackScholesGreeksCalculator:
    def __init__(self, *, risk_free_rate: float = 0.06) -> None:
        self.risk_free_rate = risk_free_rate

    def calculate(self, context: MarketContext) -> AtmOptionGreeks | None:
        chain = context.option_chain
        if chain is None or chain.spot_price <= 0:
            return None
        expiry_date = _expiry_date(chain.expiry)
        if expiry_date is None:
            return None
        days_to_expiry = (expiry_date.date() - context.snapshot.timestamp.date()).days
        if days_to_expiry < 0:
            return None
        strikes = set(chain.call_iv) | set(chain.put_iv)
        if not strikes:
            return None
        strike = min(strikes, key=lambda value: (abs(value - chain.spot_price), value))
        time_to_expiry = max(days_to_expiry, 1) / 365
        call = self._option_greeks(
            spot=chain.spot_price,
            strike=strike,
            iv=chain.call_iv.get(strike),
            time_to_expiry=time_to_expiry,
            is_call=True,
        )
        put = self._option_greeks(
            spot=chain.spot_price,
            strike=strike,
            iv=chain.put_iv.get(strike),
            time_to_expiry=time_to_expiry,
            is_call=False,
        )
        if call is None and put is None:
            return None
        return AtmOptionGreeks(strike=strike, call=call, put=put)

    def gamma(
        self,
        *,
        spot: float,
        strike: float,
        iv: float,
        days_to_expiry: int,
    ) -> float | None:
        if days_to_expiry < 0:
            return None
        greeks = self._option_greeks(
            spot=spot,
            strike=strike,
            iv=iv,
            time_to_expiry=max(days_to_expiry, 1) / 365,
            is_call=True,
        )
        return greeks.gamma if greeks is not None else None

    def _option_greeks(
        self,
        *,
        spot: float,
        strike: float,
        iv: float | None,
        time_to_expiry: float,
        is_call: bool,
    ) -> OptionGreeks | None:
        if iv is None or iv <= 0 or strike <= 0:
            return None
        volatility = iv / 100 if iv > 1 else iv
        volatility_time = volatility * sqrt(time_to_expiry)
        if volatility_time <= 0:
            return None
        d1 = (
            log(spot / strike)
            + (self.risk_free_rate + (volatility**2 / 2)) * time_to_expiry
        ) / volatility_time
        d2 = d1 - volatility_time
        density = exp(-(d1**2) / 2) / sqrt(2 * pi)
        discount = exp(-self.risk_free_rate * time_to_expiry)
        delta = _cdf(d1) if is_call else _cdf(d1) - 1
        gamma = density / (spot * volatility_time)
        theta = -(spot * density * volatility) / (2 * sqrt(time_to_expiry))
        if is_call:
            theta -= self.risk_free_rate * strike * discount * _cdf(d2)
        else:
            theta += self.risk_free_rate * strike * discount * _cdf(-d2)
        vega = spot * density * sqrt(time_to_expiry) / 100
        return OptionGreeks(delta=delta, gamma=gamma, theta=theta / 365, vega=vega)


def _cdf(value: float) -> float:
    return (1 + erf(value / sqrt(2))) / 2


def _expiry_date(expiry: str) -> datetime | None:
    for date_format in ("%Y-%m-%d", "%d%b%Y", "%d-%b-%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(expiry, date_format)
        except ValueError:
            continue
    return None
