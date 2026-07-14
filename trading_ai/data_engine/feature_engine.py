from datetime import date, datetime, timedelta

from trading_ai.data_engine.greeks import BlackScholesGreeksCalculator
from trading_ai.data_engine.implied_volatility import OptionImpliedVolatilityCalculator
from trading_ai.data_engine.indian_market_data import NormalizedTick, OhlcCandleBuilder
from trading_ai.data_engine.technicals import TechnicalIndicatorHistory
from trading_ai.data_engine.volatility import VolatilityFeatureHistory
from trading_ai.models import (
    FeatureSet,
    MarketContext,
    MarketSnapshot,
    TimeframeTechnicalFeatures,
)


class FeatureEngine:
    def __init__(
        self,
        *,
        exchange_closed_dates: frozenset[date] = frozenset(),
        exchange_holiday_calendar_configured: bool = False,
        risk_free_rate: float = 0.06,
        technical_history_limit: int = 200,
        volatility_history_limit: int = 200,
        candle_interval_seconds: int = 60,
    ) -> None:
        self.exchange_closed_dates = exchange_closed_dates
        self.exchange_holiday_calendar_configured = exchange_holiday_calendar_configured
        self.iv_calculator = OptionImpliedVolatilityCalculator(risk_free_rate=risk_free_rate)
        self.greeks_calculator = BlackScholesGreeksCalculator(risk_free_rate=risk_free_rate)
        self.technicals = TechnicalIndicatorHistory(history_limit=technical_history_limit)
        self.volatility = VolatilityFeatureHistory(history_limit=volatility_history_limit)
        self.candles = OhlcCandleBuilder(interval_seconds=candle_interval_seconds)
        self.timeframe_candles = {
            300: OhlcCandleBuilder(interval_seconds=300),
            900: OhlcCandleBuilder(interval_seconds=900),
        }
        self.timeframe_technicals = {
            300: TechnicalIndicatorHistory(history_limit=technical_history_limit),
            900: TechnicalIndicatorHistory(history_limit=technical_history_limit),
        }
        self._current_candle_iv: dict[str, float | None] = {}
        self._option_flow_baselines: dict[tuple[str, str, str], tuple[int, int, int, int]] = {}
        self._crypto_baselines: dict[
            tuple[str, str],
            tuple[int, float | None, float | None, float | None, float | None],
        ] = {}

    def prime(self, snapshots: list[MarketSnapshot]) -> None:
        for snapshot in sorted(snapshots, key=lambda item: item.timestamp):
            self.technicals.update(snapshot)
            self.volatility.update(snapshot, option_iv=snapshot.iv)
            self._update_timeframes(snapshot)

    def build(self, context: MarketContext) -> FeatureSet:
        context = self.iv_calculator.enrich(context)
        snapshot = context.snapshot
        option_chain = context.option_chain
        option_flow = self._option_flow_changes(context)
        microstructure = self._microstructure_features(context)
        liquidity_map = self._option_liquidity_map(context)
        crypto_context = self._crypto_context(context, microstructure)
        option_iv = self._option_iv_features(context)
        gamma_exposure = self._gamma_exposure_proxy(context)
        current_iv = self._current_iv(snapshot.iv, option_iv)
        previous_iv = self._current_candle_iv.get(snapshot.symbol)
        _, completed_candle = self.candles.update(
            NormalizedTick.from_snapshot(snapshot)
        )
        if completed_candle is not None:
            completed_snapshot = completed_candle.to_snapshot()
            self.technicals.update(completed_snapshot)
            self.volatility.update(completed_snapshot, option_iv=previous_iv)
        self._update_timeframes(snapshot)
        self._current_candle_iv[snapshot.symbol] = current_iv
        technicals = self.technicals.latest(snapshot.symbol, as_of=snapshot)
        technical_5m = self._timeframe_features(snapshot.symbol, 300)
        technical_15m = self._timeframe_features(snapshot.symbol, 900)
        price_pattern = self.technicals.price_pattern_context(snapshot.symbol)
        volatility = self.volatility.latest(snapshot.symbol)

        price_vs_vwap_pct = ((snapshot.last_price - snapshot.vwap) / snapshot.vwap) * 100
        intraday_range_pct = ((snapshot.high - snapshot.low) / snapshot.open) * 100
        momentum_pct = ((snapshot.last_price - snapshot.open) / snapshot.open) * 100

        return FeatureSet(
            symbol=snapshot.symbol,
            price_vs_vwap_pct=price_vs_vwap_pct,
            intraday_range_pct=intraday_range_pct,
            momentum_pct=momentum_pct,
            pcr=option_chain.pcr if option_chain else 0.0,
            iv=self._current_iv(snapshot.iv, option_iv) or 0.0,
            india_vix=snapshot.india_vix,
            regime_hint=snapshot.regime_hint,
            technical_5m=technical_5m,
            technical_15m=technical_15m,
            technical_history_count=technicals.history_count,
            previous_close=technicals.previous_close,
            ema_9=technicals.ema_9,
            ema_21=technicals.ema_21,
            ema_44=technicals.ema_44,
            ema_fast=technicals.ema_fast,
            ema_slow=technicals.ema_slow,
            previous_ema_fast=technicals.previous_ema_fast,
            previous_ema_slow=technicals.previous_ema_slow,
            rsi=technicals.rsi,
            previous_rsi=technicals.previous_rsi,
            macd=technicals.macd,
            macd_signal=technicals.macd_signal,
            previous_macd=technicals.previous_macd,
            previous_macd_signal=technicals.previous_macd_signal,
            atr=technicals.atr,
            cpr_pivot=technicals.cpr_pivot,
            cpr_bottom_central=technicals.cpr_bottom_central,
            cpr_top_central=technicals.cpr_top_central,
            supertrend=technicals.supertrend,
            supertrend_direction=technicals.supertrend_direction,
            price_history_count=price_pattern.history_count,
            prior_range_high=price_pattern.prior_range_high,
            prior_range_low=price_pattern.prior_range_low,
            range_breakout=price_pattern.range_breakout,
            confirmed_fractal=price_pattern.confirmed_fractal,
            option_iv_available=option_iv is not None,
            average_call_iv=option_iv[0] if option_iv else None,
            average_put_iv=option_iv[1] if option_iv else None,
            atm_call_iv=option_iv[2] if option_iv else None,
            atm_put_iv=option_iv[3] if option_iv else None,
            put_call_iv_skew=option_iv[4] if option_iv else None,
            gamma_exposure_proxy_available=gamma_exposure is not None,
            call_gamma_oi_proxy=gamma_exposure[0] if gamma_exposure else None,
            put_gamma_oi_proxy=gamma_exposure[1] if gamma_exposure else None,
            net_gamma_oi_proxy=gamma_exposure[2] if gamma_exposure else None,
            volatility_history_count=volatility.history_count,
            realized_volatility_pct=volatility.realized_volatility_pct,
            iv_history_count=volatility.iv_history_count,
            iv_percentile=volatility.iv_percentile,
            option_expiry=option_chain.expiry if option_chain else None,
            calendar_days_to_expiry=self._calendar_days_to_expiry(
                option_chain.expiry if option_chain else None,
                snapshot.timestamp,
            ),
            trading_days_to_expiry=self._trading_days_to_expiry(
                option_chain.expiry if option_chain else None,
                snapshot.timestamp,
            ),
            exchange_holiday_calendar_configured=self.exchange_holiday_calendar_configured,
            expiry_phase=self._expiry_phase(
                option_chain.expiry if option_chain else None,
                snapshot.timestamp,
            ),
            atm_option_greeks=self.greeks_calculator.calculate(context),
            option_flow_baseline_available=option_flow is not None,
            call_oi_change=option_flow[0] if option_flow else None,
            put_oi_change=option_flow[1] if option_flow else None,
            call_volume_change=option_flow[2] if option_flow else None,
            put_volume_change=option_flow[3] if option_flow else None,
            market_depth_available=microstructure is not None,
            average_bid_ask_spread_pct=microstructure[0] if microstructure else None,
            order_book_imbalance=microstructure[1] if microstructure else None,
            total_bid_depth_quantity=microstructure[2] if microstructure else 0,
            total_ask_depth_quantity=microstructure[3] if microstructure else 0,
            liquidity_map_available=liquidity_map is not None,
            strongest_bid_liquidity_strike=liquidity_map[0] if liquidity_map else None,
            strongest_bid_liquidity_quantity=liquidity_map[1] if liquidity_map else 0,
            strongest_ask_liquidity_strike=liquidity_map[2] if liquidity_map else None,
            strongest_ask_liquidity_quantity=liquidity_map[3] if liquidity_map else 0,
            market_breadth_available=context.breadth is not None,
            expected_breadth_constituent_count=(
                context.breadth.expected_constituent_count if context.breadth else 0
            ),
            breadth_constituent_count=(
                context.breadth.constituent_count if context.breadth else 0
            ),
            breadth_coverage_pct=(
                context.breadth.coverage_pct if context.breadth else None
            ),
            advancing_constituents=(
                context.breadth.advancing if context.breadth else 0
            ),
            declining_constituents=(
                context.breadth.declining if context.breadth else 0
            ),
            advance_decline_ratio=(
                context.breadth.advance_decline_ratio if context.breadth else None
            ),
            pct_constituents_above_vwap=(
                context.breadth.pct_above_vwap if context.breadth else None
            ),
            pct_constituents_above_open=(
                context.breadth.pct_above_open if context.breadth else None
            ),
            pct_constituents_above_ema20=(
                context.breadth.pct_above_ema20 if context.breadth else None
            ),
            weighted_breadth_score=(
                context.breadth.weighted_breadth_score if context.breadth else None
            ),
            weighted_index_contribution_pct=(
                context.breadth.weighted_index_contribution_pct
                if context.breadth
                else None
            ),
            leading_sector=(
                max(context.breadth.sectors, key=lambda sector: sector.weighted_score).sector
                if context.breadth and context.breadth.sectors
                else None
            ),
            lagging_sector=(
                min(context.breadth.sectors, key=lambda sector: sector.weighted_score).sector
                if context.breadth and context.breadth.sectors
                else None
            ),
            event_context_available=context.event_context is not None,
            event_context_item_count=(
                context.event_context.item_count if context.event_context else 0
            ),
            average_macro_sentiment=(
                context.event_context.average_macro_sentiment
                if context.event_context
                else None
            ),
            average_news_sentiment=(
                context.event_context.average_news_sentiment
                if context.event_context
                else None
            ),
            strongest_macro_event=(
                context.event_context.strongest_macro_event
                if context.event_context
                else None
            ),
            strongest_news_headline=(
                context.event_context.strongest_headline
                if context.event_context
                else None
            ),
            crypto_context_available=crypto_context is not None,
            crypto_baseline_available=crypto_context[0] if crypto_context else False,
            crypto_basis_pct=crypto_context[1] if crypto_context else None,
            crypto_funding_rate=crypto_context[2] if crypto_context else None,
            crypto_oi=crypto_context[3] if crypto_context else None,
            crypto_oi_change=crypto_context[4] if crypto_context else None,
            crypto_turnover=crypto_context[5] if crypto_context else None,
            crypto_turnover_change=crypto_context[6] if crypto_context else None,
            crypto_basis_change_pct=crypto_context[7] if crypto_context else None,
            crypto_funding_rate_change=crypto_context[8] if crypto_context else None,
            crypto_depth_imbalance_change=crypto_context[9] if crypto_context else None,
            crypto_session_return_pct=(
                ((snapshot.last_price - snapshot.open) / snapshot.open) * 100
                if crypto_context and snapshot.open
                else None
            ),
            crypto_btc_eth_correlation=(
                snapshot.peer_correlation if crypto_context else None
            ),
            crypto_mark_history_count=snapshot.crypto_mark_history_count,
            crypto_bounded_return_pct=snapshot.crypto_bounded_return_pct,
            crypto_bounded_volatility_pct=snapshot.crypto_bounded_volatility_pct,
            crypto_candle_history_count=snapshot.crypto_candle_history_count,
            crypto_candle_return_pct=snapshot.crypto_candle_return_pct,
            crypto_candle_volatility_pct=snapshot.crypto_candle_volatility_pct,
            crypto_top15_depth_available=snapshot.crypto_top15_depth_available,
            crypto_top15_depth_imbalance=snapshot.crypto_top15_depth_imbalance,
            crypto_top15_bid_quantity=snapshot.crypto_top15_bid_quantity,
            crypto_top15_ask_quantity=snapshot.crypto_top15_ask_quantity,
            crypto_trade_flow_available=snapshot.crypto_trade_flow_available,
            crypto_aggressive_buy_volume=snapshot.crypto_aggressive_buy_volume,
            crypto_aggressive_sell_volume=snapshot.crypto_aggressive_sell_volume,
            crypto_trade_flow_imbalance=snapshot.crypto_trade_flow_imbalance,
            crypto_trade_flow_window_seconds=snapshot.crypto_trade_flow_window_seconds,
            crypto_funding_history_count=snapshot.crypto_funding_history_count,
            crypto_funding_percentile=snapshot.crypto_funding_percentile,
            crypto_oi_history_count=snapshot.crypto_oi_history_count,
            crypto_oi_percentile=snapshot.crypto_oi_percentile,
            crypto_exchange_status=snapshot.crypto_exchange_status,
            crypto_exchange_event=snapshot.crypto_exchange_event,
            crypto_long_account_ratio=snapshot.crypto_long_account_ratio,
            crypto_short_account_ratio=snapshot.crypto_short_account_ratio,
            crypto_long_liquidation_notional=snapshot.crypto_long_liquidation_notional,
            crypto_short_liquidation_notional=snapshot.crypto_short_liquidation_notional,
            crypto_liquidation_window_seconds=snapshot.crypto_liquidation_window_seconds,
        )

    def _update_timeframes(self, snapshot: MarketSnapshot) -> None:
        tick = NormalizedTick.from_snapshot(snapshot)
        for interval_seconds, builder in self.timeframe_candles.items():
            _, completed = builder.update(tick)
            if completed is not None:
                self.timeframe_technicals[interval_seconds].update(
                    completed.to_snapshot()
                )

    def _timeframe_features(
        self,
        symbol: str,
        interval_seconds: int,
    ) -> TimeframeTechnicalFeatures:
        technicals = self.timeframe_technicals[interval_seconds].latest(symbol)
        return TimeframeTechnicalFeatures(
            history_count=technicals.history_count,
            ema_fast=technicals.ema_fast,
            ema_slow=technicals.ema_slow,
            previous_ema_fast=technicals.previous_ema_fast,
            previous_ema_slow=technicals.previous_ema_slow,
            rsi=technicals.rsi,
            macd=technicals.macd,
            macd_signal=technicals.macd_signal,
            atr=technicals.atr,
            supertrend_direction=technicals.supertrend_direction,
            price_vs_vwap_pct=self._timeframe_price_vs_vwap_pct(
                symbol,
                interval_seconds,
            ),
        )

    def _timeframe_price_vs_vwap_pct(
        self,
        symbol: str,
        interval_seconds: int,
    ) -> float | None:
        completed = self.timeframe_candles[interval_seconds].completed(symbol)
        if not completed:
            return None
        candle = completed[-1]
        if candle.volume_delta <= 0 or candle.vwap == 0:
            return None
        return ((candle.close - candle.vwap) / candle.vwap) * 100

    def _crypto_context(
        self,
        context: MarketContext,
        microstructure: tuple[float, float, int, int] | None,
    ) -> tuple[bool, float | None, float | None, int, int | None, float | None, float | None, float | None, float | None, float | None] | None:
        snapshot = context.snapshot
        if not snapshot.regime_hint.startswith("delta_crypto"):
            return None
        basis = (
            ((snapshot.mark_price - snapshot.spot_price) / snapshot.spot_price) * 100
            if snapshot.mark_price is not None and snapshot.spot_price
            else None
        )
        imbalance = microstructure[1] if microstructure else None
        current = (snapshot.oi, snapshot.turnover, basis, snapshot.funding_rate, imbalance)
        key = (snapshot.symbol, snapshot.timestamp.date().isoformat())
        baseline = self._crypto_baselines.get(key)
        if baseline is None:
            self._crypto_baselines[key] = current
            return False, basis, snapshot.funding_rate, snapshot.oi, None, snapshot.turnover, None, None, None, None
        return (
            True,
            basis,
            snapshot.funding_rate,
            snapshot.oi,
            snapshot.oi - baseline[0],
            snapshot.turnover,
            _change(snapshot.turnover, baseline[1]),
            _change(basis, baseline[2]),
            _change(snapshot.funding_rate, baseline[3]),
            _change(imbalance, baseline[4]),
        )

    @staticmethod
    def _microstructure_features(context: MarketContext) -> tuple[float, float, int, int] | None:
        chain = context.option_chain
        if chain is None:
            snapshot = context.snapshot
            if (
                snapshot.best_bid is None
                or snapshot.best_ask is None
                or snapshot.best_bid <= 0
                or snapshot.best_ask < snapshot.best_bid
                or not (snapshot.bid_quantity + snapshot.ask_quantity)
            ):
                return None
            midpoint = (snapshot.best_bid + snapshot.best_ask) / 2
            spread = ((snapshot.best_ask - snapshot.best_bid) / midpoint) * 100
            total_quantity = snapshot.bid_quantity + snapshot.ask_quantity
            imbalance = (snapshot.bid_quantity - snapshot.ask_quantity) / total_quantity
            return spread, imbalance, snapshot.bid_quantity, snapshot.ask_quantity
        spreads = []
        for bids, asks in (
            (chain.call_best_bid, chain.call_best_ask),
            (chain.put_best_bid, chain.put_best_ask),
        ):
            for strike, bid in bids.items():
                ask = asks.get(strike)
                if ask is None or bid <= 0 or ask < bid:
                    continue
                midpoint = (bid + ask) / 2
                spreads.append(((ask - bid) / midpoint) * 100)
        bid_quantity = sum(chain.call_bid_quantity.values()) + sum(chain.put_bid_quantity.values())
        ask_quantity = sum(chain.call_ask_quantity.values()) + sum(chain.put_ask_quantity.values())
        total_quantity = bid_quantity + ask_quantity
        if not spreads or not total_quantity:
            return None
        imbalance = (bid_quantity - ask_quantity) / total_quantity
        return sum(spreads) / len(spreads), imbalance, bid_quantity, ask_quantity

    @staticmethod
    def _option_liquidity_map(
        context: MarketContext,
    ) -> tuple[float | None, int, float | None, int] | None:
        chain = context.option_chain
        if chain is None:
            return None
        bid_depth: dict[float, int] = {}
        ask_depth: dict[float, int] = {}
        for depths, combined in (
            (chain.call_bid_quantity, bid_depth),
            (chain.put_bid_quantity, bid_depth),
            (chain.call_ask_quantity, ask_depth),
            (chain.put_ask_quantity, ask_depth),
        ):
            for strike, quantity in depths.items():
                combined[strike] = combined.get(strike, 0) + quantity
        if not bid_depth and not ask_depth:
            return None

        def strongest(depth: dict[float, int]) -> tuple[float | None, int]:
            if not depth:
                return None, 0
            return max(
                depth.items(),
                key=lambda item: (item[1], -abs(item[0] - chain.spot_price), -item[0]),
            )

        bid_strike, bid_quantity = strongest(bid_depth)
        ask_strike, ask_quantity = strongest(ask_depth)
        return bid_strike, bid_quantity, ask_strike, ask_quantity

    @staticmethod
    def _option_iv_features(
        context: MarketContext,
    ) -> tuple[float | None, float | None, float | None, float | None, float | None] | None:
        chain = context.option_chain
        if chain is None or not (chain.call_iv or chain.put_iv):
            return None

        def average(values: dict[float, float]) -> float | None:
            positive_values = [value for value in values.values() if value > 0]
            return sum(positive_values) / len(positive_values) if positive_values else None

        common_strikes = set(chain.call_iv) & set(chain.put_iv)
        nearest_strike = (
            min(common_strikes, key=lambda strike: (abs(strike - chain.spot_price), strike))
            if common_strikes
            else None
        )
        call_iv = chain.call_iv.get(nearest_strike) if nearest_strike is not None else None
        put_iv = chain.put_iv.get(nearest_strike) if nearest_strike is not None else None
        skew = put_iv - call_iv if put_iv is not None and call_iv is not None else None
        return average(chain.call_iv), average(chain.put_iv), call_iv, put_iv, skew

    @staticmethod
    def _current_iv(
        snapshot_iv: float,
        option_iv: tuple[float | None, float | None, float | None, float | None, float | None] | None,
    ) -> float | None:
        if option_iv is not None:
            averages = [value for value in option_iv[:2] if value is not None]
            if averages:
                return sum(averages) / len(averages)
        return snapshot_iv if snapshot_iv > 0 else None

    def _gamma_exposure_proxy(
        self,
        context: MarketContext,
    ) -> tuple[float, float, float] | None:
        chain = context.option_chain
        if chain is None:
            return None
        days_to_expiry = self._calendar_days_to_expiry(chain.expiry, context.snapshot.timestamp)
        if days_to_expiry is None or days_to_expiry < 0:
            return None

        def gamma_oi(oi_by_strike: dict[float, int], iv_by_strike: dict[float, float]) -> float:
            total = 0.0
            for strike, oi in oi_by_strike.items():
                iv = iv_by_strike.get(strike)
                if iv is None or oi <= 0:
                    continue
                gamma = self.greeks_calculator.gamma(
                    spot=chain.spot_price,
                    strike=strike,
                    iv=iv,
                    days_to_expiry=days_to_expiry,
                )
                if gamma is not None:
                    total += gamma * oi
            return total

        call_gamma_oi = gamma_oi(chain.call_oi, chain.call_iv)
        put_gamma_oi = gamma_oi(chain.put_oi, chain.put_iv)
        if not call_gamma_oi and not put_gamma_oi:
            return None
        return call_gamma_oi, put_gamma_oi, call_gamma_oi - put_gamma_oi

    def _option_flow_changes(self, context: MarketContext) -> tuple[int, int, int, int] | None:
        chain = context.option_chain
        if chain is None:
            return None
        totals = (
            sum(chain.call_oi.values()),
            sum(chain.put_oi.values()),
            sum(chain.call_volume.values()),
            sum(chain.put_volume.values()),
        )
        key = (
            context.snapshot.symbol,
            chain.expiry,
            context.snapshot.timestamp.date().isoformat(),
        )
        if key not in self._option_flow_baselines:
            self._option_flow_baselines[key] = totals
            return None
        baseline = self._option_flow_baselines[key]
        return tuple(current - initial for current, initial in zip(totals, baseline))

    @staticmethod
    def _calendar_days_to_expiry(expiry: str | None, timestamp: datetime) -> int | None:
        expiry_date = FeatureEngine._expiry_date(expiry)
        if expiry_date is None:
            return None
        return (expiry_date - timestamp.date()).days

    def _trading_days_to_expiry(self, expiry: str | None, timestamp: datetime) -> int | None:
        expiry_date = self._expiry_date(expiry)
        if expiry_date is None:
            return None
        current_date = timestamp.date()
        direction = 1 if expiry_date >= current_date else -1
        cursor = current_date
        trading_days = 0
        while cursor != expiry_date:
            cursor += timedelta(days=direction)
            if cursor.weekday() < 5 and cursor not in self.exchange_closed_dates:
                trading_days += direction
        return trading_days

    @staticmethod
    def _expiry_date(expiry: str | None) -> date | None:
        if not expiry:
            return None
        for date_format in ("%Y-%m-%d", "%d%b%Y", "%d-%b-%Y", "%d/%m/%Y"):
            try:
                return datetime.strptime(expiry, date_format).date()
            except ValueError:
                continue
        return None

    @classmethod
    def _expiry_phase(cls, expiry: str | None, timestamp: datetime) -> str:
        days = cls._calendar_days_to_expiry(expiry, timestamp)
        if days is None:
            return "unknown"
        if days < 0:
            return "expired"
        if days == 0:
            return "expiry_day"
        if days <= 2:
            return "expiry_window"
        if days <= 7:
            return "near_expiry"
        return "standard"


def _change(current: float | None, baseline: float | None) -> float | None:
    if current is None or baseline is None:
        return None
    return current - baseline
