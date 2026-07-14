from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import replace

from trading_ai.models import AdvisorySignal, FeatureSet, MarketContext


class BaseAdvisoryAgent(ABC):
    name: str
    category: str
    required_data: tuple[str, ...] = ()

    @abstractmethod
    def analyze(self, context: MarketContext, features: FeatureSet) -> AdvisorySignal:
        """Return an advisory signal that never changes the trade by itself."""

    def _missing(self, *items: str) -> AdvisorySignal:
        return AdvisorySignal(
            agent_name=self.name,
            category=self.category,
            opinion="abstain",
            confidence=0.0,
            data_status="missing",
            influenced_decision=False,
            reasons=["Required data unavailable; agent did not influence decision."],
            missing_data=list(items or self.required_data),
        )


class ExpiryBehaviorAgent(BaseAdvisoryAgent):
    name = "expiry_behavior_agent"
    category = "options"
    required_data = ("option_chain.expiry",)

    def analyze(self, context: MarketContext, features: FeatureSet) -> AdvisorySignal:
        chain = context.option_chain
        if chain is None or not chain.expiry:
            return self._missing()
        if features.calendar_days_to_expiry is None:
            return AdvisorySignal(
                agent_name=self.name,
                category=self.category,
                opinion="expiry_date_unparsed",
                confidence=20.0,
                data_status="partial",
                influenced_decision=False,
                reasons=[f"Option expiry label is {chain.expiry}; a dated expiry is required for calendar analysis."],
                missing_data=["normalized_expiry_date"],
            )
        return AdvisorySignal(
            agent_name=self.name,
            category=self.category,
            opinion=features.expiry_phase,
            confidence=65.0,
            data_status="partial",
            influenced_decision=False,
            reasons=[
                f"Option expiry is {chain.expiry}; calendar days to expiry="
                f"{features.calendar_days_to_expiry}, trading days to expiry="
                f"{features.trading_days_to_expiry}."
            ],
            missing_data=(
                []
                if features.exchange_holiday_calendar_configured
                else ["exchange_holiday_calendar"]
            ),
        )


class LiquidityAgent(BaseAdvisoryAgent):
    name = "liquidity_agent"
    category = "options"
    required_data = ("option_chain.call_volume", "option_chain.put_volume", "option_chain.oi")

    def analyze(self, context: MarketContext, features: FeatureSet) -> AdvisorySignal:
        chain = context.option_chain
        if chain is None:
            return self._missing()
        total_volume = sum(chain.call_volume.values()) + sum(chain.put_volume.values())
        total_oi = sum(chain.call_oi.values()) + sum(chain.put_oi.values())
        if not total_volume and not total_oi:
            return self._missing(*self.required_data)
        flow_reason = ""
        opinion = "liquidity_observable"
        confidence = 55.0
        if features.option_flow_baseline_available:
            volume_change = (features.call_volume_change or 0) + (features.put_volume_change or 0)
            flow_reason = f" Intraday option volume change={volume_change}."
            opinion = "liquidity_change_observed"
            confidence = 65.0
        return AdvisorySignal(
            agent_name=self.name,
            category=self.category,
            opinion=opinion,
            confidence=confidence,
            data_status="partial",
            influenced_decision=False,
            reasons=[f"Observed option volume={total_volume} and OI={total_oi}.{flow_reason} Market depth is not wired yet."],
        )


class SmartMoneyOiAgent(BaseAdvisoryAgent):
    name = "smart_money_oi_agent"
    category = "options"
    required_data = ("option_chain.call_oi", "option_chain.put_oi")

    def analyze(self, context: MarketContext, features: FeatureSet) -> AdvisorySignal:
        chain = context.option_chain
        if chain is None or not (chain.call_oi or chain.put_oi):
            return self._missing()
        call_oi = sum(chain.call_oi.values())
        put_oi = sum(chain.put_oi.values())
        if features.option_flow_baseline_available:
            call_oi_change = features.call_oi_change or 0
            put_oi_change = features.put_oi_change or 0
            if put_oi_change > call_oi_change:
                opinion = "put_oi_building_faster"
            elif call_oi_change > put_oi_change:
                opinion = "call_oi_building_faster"
            else:
                opinion = "balanced_oi_change"
            reason = (
                f"Intraday call OI change={call_oi_change}, put OI change={put_oi_change}; "
                "OI is a flow proxy, not proof of institutional activity."
            )
        elif put_oi > call_oi:
            opinion = "put_oi_dominant"
            reason = f"Call OI={call_oi}, put OI={put_oi}; true institutional flow is not available."
        elif call_oi > put_oi:
            opinion = "call_oi_dominant"
            reason = f"Call OI={call_oi}, put OI={put_oi}; true institutional flow is not available."
        else:
            opinion = "balanced_oi"
            reason = f"Call OI={call_oi}, put OI={put_oi}; true institutional flow is not available."
        return AdvisorySignal(
            agent_name=self.name,
            category=self.category,
            opinion=opinion,
            confidence=50.0,
            data_status="partial",
            influenced_decision=False,
            reasons=[reason],
        )


class GreeksAvailabilityAgent(BaseAdvisoryAgent):
    name = "greeks_agent"
    category = "options"
    required_data = ("delta", "gamma", "theta", "vega")

    def analyze(self, context: MarketContext, features: FeatureSet) -> AdvisorySignal:
        greeks = features.atm_option_greeks
        if greeks is None:
            return self._missing("option_chain.iv", "normalized_expiry_date")
        missing_data = []
        if greeks.call is None:
            missing_data.append("option_chain.call_iv")
        if greeks.put is None:
            missing_data.append("option_chain.put_iv")

        def summary(side: str, values) -> str:
            if values is None:
                return f"{side}=unavailable"
            return (
                f"{side}: delta={values.delta:.3f}, gamma={values.gamma:.6f}, "
                f"theta/day={values.theta:.3f}, vega={values.vega:.3f}"
            )

        return AdvisorySignal(
            agent_name=self.name,
            category=self.category,
            opinion="atm_greeks_available",
            confidence=60.0,
            data_status="complete" if not missing_data else "partial",
            influenced_decision=False,
            reasons=[
                f"Nearest-strike Greeks at {greeks.strike:g}: "
                f"{summary('call', greeks.call)}; {summary('put', greeks.put)}."
            ],
            missing_data=missing_data,
        )


class SectorRotationAgent(BaseAdvisoryAgent):
    name = "sector_rotation_agent"
    category = "breadth"
    required_data = ("sector_breadth", "constituent_performance")

    def analyze(self, context: MarketContext, features: FeatureSet) -> AdvisorySignal:
        if not features.market_breadth_available:
            return self._missing()
        score = features.weighted_breadth_score or 0.0
        opinion = (
            "broad_market_strength"
            if score > 0.2
            else "broad_market_weakness"
            if score < -0.2
            else "mixed_market_breadth"
        )
        return AdvisorySignal(
            agent_name=self.name,
            category=self.category,
            opinion=opinion,
            confidence=60.0,
            data_status="complete",
            influenced_decision=False,
            reasons=[
                f"Constituents={features.breadth_constituent_count}, "
                f"coverage={features.breadth_coverage_pct:.2f}%, "
                f"advancing={features.advancing_constituents}, "
                f"declining={features.declining_constituents}, "
                f"A/D={features.advance_decline_ratio}, "
                f"above VWAP={features.pct_constituents_above_vwap:.2f}%, "
                f"weighted score={score:.3f}; leading={features.leading_sector}, "
                f"lagging={features.lagging_sector}."
            ],
        )


class IntermarketAgent(BaseAdvisoryAgent):
    name = "intermarket_agent"
    category = "macro"
    required_data = ("gift_nifty", "usdinr", "crude", "dxy", "global_indices")

    def analyze(self, context: MarketContext, features: FeatureSet) -> AdvisorySignal:
        if not features.event_context_available:
            return self._missing()
        sentiment = features.average_macro_sentiment
        if sentiment is None:
            return self._missing("macro_event_feed")
        opinion = (
            "macro_tailwind"
            if sentiment > 0.2
            else "macro_headwind"
            if sentiment < -0.2
            else "macro_neutral"
        )
        return AdvisorySignal(
            agent_name=self.name,
            category=self.category,
            opinion=opinion,
            confidence=55.0,
            data_status="partial",
            influenced_decision=False,
            reasons=[
                f"Macro sentiment={sentiment:.3f} from "
                f"{features.event_context_item_count} preprocessed event items; "
                f"strongest event={features.strongest_macro_event}."
            ],
            missing_data=["live_cross_asset_prices"],
        )


class SentimentAgent(BaseAdvisoryAgent):
    name = "sentiment_agent"
    category = "news"
    required_data = ("news_feed", "event_calendar", "sentiment_score")

    def analyze(self, context: MarketContext, features: FeatureSet) -> AdvisorySignal:
        if not features.event_context_available:
            return self._missing()
        sentiment = features.average_news_sentiment
        if sentiment is None:
            return self._missing("preprocessed_news_sentiment")
        opinion = (
            "positive_news_sentiment"
            if sentiment > 0.2
            else "negative_news_sentiment"
            if sentiment < -0.2
            else "neutral_news_sentiment"
        )
        return AdvisorySignal(
            agent_name=self.name,
            category=self.category,
            opinion=opinion,
            confidence=55.0,
            data_status="partial",
            influenced_decision=False,
            reasons=[
                f"News sentiment={sentiment:.3f}; strongest headline="
                f"{features.strongest_news_headline}."
            ],
            missing_data=["source_reliability_scoring"],
        )


class HistoricalAnalogAgent(BaseAdvisoryAgent):
    name = "historical_analog_agent"
    category = "memory"
    required_data = ("historical_setup_database", "similarity_score")

    def analyze(self, context: MarketContext, features: FeatureSet) -> AdvisorySignal:
        return self._missing()


class MicrostructureAgent(BaseAdvisoryAgent):
    name = "microstructure_agent"
    category = "order_flow"
    required_data = ("market_depth", "bid_ask_spread", "order_book_imbalance")

    def analyze(self, context: MarketContext, features: FeatureSet) -> AdvisorySignal:
        if not features.market_depth_available:
            return self._missing()
        imbalance = features.order_book_imbalance or 0.0
        if imbalance > 0.1:
            opinion = "bid_depth_dominant"
        elif imbalance < -0.1:
            opinion = "ask_depth_dominant"
        else:
            opinion = "balanced_top_of_book"
        return AdvisorySignal(
            agent_name=self.name,
            category=self.category,
            opinion=opinion,
            confidence=55.0,
            data_status="partial",
            influenced_decision=False,
            reasons=[
                f"Best-level spread={features.average_bid_ask_spread_pct:.2f}% and "
                f"depth imbalance={imbalance:.3f}; strongest bid zone="
                f"{features.strongest_bid_liquidity_strike} "
                f"({features.strongest_bid_liquidity_quantity}) and ask zone="
                f"{features.strongest_ask_liquidity_strike} "
                f"({features.strongest_ask_liquidity_quantity})."
            ],
            missing_data=["depth_history", "multi_level_order_book"],
        )


class QuantFactorAdvisoryAgent(BaseAdvisoryAgent):
    name = "quant_factor_advisory_agent"
    category = "quant"

    def analyze(self, context: MarketContext, features: FeatureSet) -> AdvisorySignal:
        votes = []
        reasons = []
        missing_data = []

        for label, value in (
            ("momentum", features.momentum_pct),
            ("vwap_distance", features.price_vs_vwap_pct),
        ):
            vote = 1 if value > 0.15 else -1 if value < -0.15 else 0
            votes.append(vote)
            reasons.append(f"{label}={value:.4f}% vote={vote:+d}.")

        if features.rsi is None:
            missing_data.append("warmed_rsi")
        else:
            rsi_vote = 1 if features.rsi >= 55 else -1 if features.rsi <= 45 else 0
            votes.append(rsi_vote)
            reasons.append(f"rsi={features.rsi:.2f} vote={rsi_vote:+d}.")

        if features.pcr <= 0:
            missing_data.append("option_chain_pcr")
        else:
            pcr_vote = 1 if features.pcr >= 1.1 else -1 if features.pcr <= 0.9 else 0
            votes.append(pcr_vote)
            reasons.append(f"pcr={features.pcr:.3f} vote={pcr_vote:+d}.")

        score = sum(votes)
        opinion = (
            "quant_factors_bullish"
            if score >= 2
            else "quant_factors_bearish"
            if score <= -2
            else "quant_factors_mixed"
        )
        return AdvisorySignal(
            agent_name=self.name,
            category=self.category,
            opinion=opinion,
            confidence=min(80.0, 50.0 + abs(score) * 10.0),
            data_status="partial" if missing_data else "complete",
            influenced_decision=False,
            reasons=[
                f"Equal-weight factor score={score:+d} from {len(votes)} available votes. "
                + " ".join(reasons),
                "No fitted model is used; this factor vote is advisory-only.",
            ],
            missing_data=missing_data,
        )


class HistoricalEodContextAdvisoryAgent(BaseAdvisoryAgent):
    name = "historical_eod_context_advisory_agent"
    category = "historical_context"

    def analyze(self, context: MarketContext, features: FeatureSet) -> AdvisorySignal:
        if not features.historical_eod_available:
            return self._missing("historical_eod_option_chain_context")
        opinion = (
            "historical_eod_bullish_support"
            if features.historical_eod_regime == "bullish_supportive"
            else "historical_eod_bearish_support"
            if features.historical_eod_regime == "bearish_supportive"
            else "historical_eod_mixed"
        )
        return AdvisorySignal(
            agent_name=self.name,
            category=self.category,
            opinion=opinion,
            confidence=60.0 if opinion != "historical_eod_mixed" else 45.0,
            data_status=(
                "complete"
                if features.historical_eod_return_5d_pct is not None
                else "partial"
            ),
            influenced_decision=False,
            reasons=[
                f"Latest completed EOD context={features.historical_eod_date}, "
                f"history={features.historical_eod_history_count}, five-session return="
                f"{features.historical_eod_return_5d_pct}, PCR={features.historical_eod_pcr}, "
                f"OI balance change={features.historical_eod_oi_balance_change}.",
                "This completed-session context cannot influence the active paper decision.",
            ],
            missing_data=(
                []
                if features.historical_eod_return_5d_pct is not None
                else ["six_completed_eod_sessions"]
            ),
        )


class CandlestickPsychologyAdvisoryAgent(BaseAdvisoryAgent):
    name = "candlestick_psychology_advisory_agent"
    category = "price_action"

    def analyze(self, context: MarketContext, features: FeatureSet) -> AdvisorySignal:
        snapshot = context.snapshot
        candle_range = snapshot.high - snapshot.low
        if candle_range <= 0:
            return self._missing("valid_ohlc_range")

        body = snapshot.close - snapshot.open
        body_ratio = abs(body) / candle_range
        upper_wick_ratio = (snapshot.high - max(snapshot.open, snapshot.close)) / candle_range
        lower_wick_ratio = (min(snapshot.open, snapshot.close) - snapshot.low) / candle_range
        if body_ratio >= 0.6:
            opinion = (
                "strong_bullish_candle_body"
                if body > 0
                else "strong_bearish_candle_body"
            )
        elif lower_wick_ratio >= 0.5 and snapshot.close >= snapshot.open:
            opinion = "bullish_lower_wick_rejection"
        elif upper_wick_ratio >= 0.5 and snapshot.close <= snapshot.open:
            opinion = "bearish_upper_wick_rejection"
        else:
            opinion = "candlestick_indecision"

        return AdvisorySignal(
            agent_name=self.name,
            category=self.category,
            opinion=opinion,
            confidence=60.0 if opinion != "candlestick_indecision" else 45.0,
            data_status="complete",
            influenced_decision=False,
            reasons=[
                f"Current OHLC shape: body={body_ratio:.3f}, upper_wick="
                f"{upper_wick_ratio:.3f}, lower_wick={lower_wick_ratio:.3f}.",
                "This describes one normalized candle and does not claim a multi-candle pattern.",
            ],
        )


class ChartPatternAdvisoryAgent(BaseAdvisoryAgent):
    name = "chart_pattern_advisory_agent"
    category = "price_pattern"

    def analyze(self, context: MarketContext, features: FeatureSet) -> AdvisorySignal:
        if features.price_history_count < 3 or features.prior_range_high is None:
            return self._missing("bounded_price_history")
        return AdvisorySignal(
            agent_name=self.name,
            category=self.category,
            opinion=features.range_breakout,
            confidence=65.0 if "breakout" in features.range_breakout else 50.0,
            data_status="complete",
            influenced_decision=False,
            reasons=[
                f"Close={context.snapshot.close:.2f}, prior range="
                f"{features.prior_range_low:.2f}-{features.prior_range_high:.2f}, "
                f"history={features.price_history_count}.",
                "This is bounded range structure, not a named chart-pattern forecast.",
            ],
        )


class FractalPatternAdvisoryAgent(BaseAdvisoryAgent):
    name = "fractal_pattern_advisory_agent"
    category = "price_pattern"

    def analyze(self, context: MarketContext, features: FeatureSet) -> AdvisorySignal:
        if features.price_history_count < 5:
            return self._missing("five_observation_price_history")
        return AdvisorySignal(
            agent_name=self.name,
            category=self.category,
            opinion=features.confirmed_fractal,
            confidence=60.0 if features.confirmed_fractal != "none" else 40.0,
            data_status="complete",
            influenced_decision=False,
            reasons=[
                "A five-observation window confirms only the center swing after "
                "two later observations; no recursive fractal forecast is claimed."
            ],
        )


class LiquidityHuntAdvisoryAgent(BaseAdvisoryAgent):
    name = "liquidity_hunt_advisory_agent"
    category = "liquidity"

    def analyze(self, context: MarketContext, features: FeatureSet) -> AdvisorySignal:
        if (
            features.price_history_count < 3
            or features.prior_range_high is None
            or features.prior_range_low is None
        ):
            return self._missing("bounded_price_history")
        snapshot = context.snapshot
        if snapshot.high > features.prior_range_high and snapshot.close <= features.prior_range_high:
            opinion = "bearish_upper_liquidity_sweep"
        elif snapshot.low < features.prior_range_low and snapshot.close >= features.prior_range_low:
            opinion = "bullish_lower_liquidity_sweep"
        else:
            opinion = "no_confirmed_liquidity_sweep"
        return AdvisorySignal(
            agent_name=self.name,
            category=self.category,
            opinion=opinion,
            confidence=65.0 if "sweep" in opinion and not opinion.startswith("no_") else 40.0,
            data_status="complete",
            influenced_decision=False,
            reasons=[
                f"Current high/low/close={snapshot.high:.2f}/{snapshot.low:.2f}/"
                f"{snapshot.close:.2f}; prior range={features.prior_range_low:.2f}-"
                f"{features.prior_range_high:.2f}.",
                "A sweep requires boundary penetration and a close back inside; "
                "this does not claim market manipulation.",
            ],
        )


class TechnicalTrendAdvisoryAgent(BaseAdvisoryAgent):
    name = "technical_trend_advisory_agent"
    category = "trend"
    required_data = ("ema_fast", "ema_slow", "rsi", "macd_signal", "supertrend")

    def analyze(self, context: MarketContext, features: FeatureSet) -> AdvisorySignal:
        missing_data = [
            item
            for item, value in (
                ("ema_fast", features.ema_fast),
                ("ema_slow", features.ema_slow),
                ("rsi", features.rsi),
                ("macd", features.macd),
                ("macd_signal", features.macd_signal),
                ("supertrend", features.supertrend),
            )
            if value is None
        ]
        if features.technical_history_count < 35 or missing_data:
            return AdvisorySignal(
                agent_name=self.name,
                category=self.category,
                opinion="technical_warmup",
                confidence=0.0,
                data_status="missing",
                influenced_decision=False,
                reasons=[
                    f"Technical history has {features.technical_history_count}/35 observations; "
                    "the agent abstains until indicators are fully warmed."
                ],
                missing_data=["technical_indicator_warmup", *missing_data],
            )
        bullish = (
            features.ema_fast > features.ema_slow
            and features.macd > features.macd_signal
            and features.supertrend_direction == "bullish"
            and features.rsi >= 50
        )
        bearish = (
            features.ema_fast < features.ema_slow
            and features.macd < features.macd_signal
            and features.supertrend_direction == "bearish"
            and features.rsi <= 50
        )
        opinion = (
            "technical_trend_bullish"
            if bullish
            else "technical_trend_bearish"
            if bearish
            else "technical_trend_mixed"
        )
        return AdvisorySignal(
            agent_name=self.name,
            category=self.category,
            opinion=opinion,
            confidence=65.0 if bullish or bearish else 45.0,
            data_status="complete",
            influenced_decision=False,
            reasons=[
                f"EMA fast={features.ema_fast:.2f}, EMA slow={features.ema_slow:.2f}, "
                f"RSI={features.rsi:.2f}, MACD={features.macd:.2f}, "
                f"signal={features.macd_signal:.2f}, "
                f"SuperTrend direction={features.supertrend_direction}."
            ],
        )


class VolatilityRegimeAdvisoryAgent(BaseAdvisoryAgent):
    name = "volatility_regime_advisory_agent"
    category = "volatility"
    required_data = ("realized_volatility_pct", "option_iv_history")

    def analyze(self, context: MarketContext, features: FeatureSet) -> AdvisorySignal:
        missing_data = []
        if features.realized_volatility_pct is None:
            missing_data.append("realized_volatility_warmup")
        if features.iv_percentile is None:
            missing_data.append("live_option_iv_history")
        if features.india_vix <= 0:
            missing_data.append("india_vix")
        if features.realized_volatility_pct is None:
            opinion = "volatility_warmup"
            confidence = 0.0
        elif features.iv_percentile is None:
            opinion = "realized_volatility_observable"
            confidence = 45.0
        elif features.iv_percentile >= 80:
            opinion = "iv_percentile_elevated"
            confidence = 65.0
        elif features.iv_percentile <= 20:
            opinion = "iv_percentile_compressed"
            confidence = 65.0
        else:
            opinion = "iv_percentile_balanced"
            confidence = 55.0
        return AdvisorySignal(
            agent_name=self.name,
            category=self.category,
            opinion=opinion,
            confidence=confidence,
            data_status="partial" if missing_data else "complete",
            influenced_decision=False,
            reasons=[
                f"Realized volatility={_fmt(features.realized_volatility_pct)}%, "
                f"IV percentile={_fmt(features.iv_percentile)}, "
                f"India VIX={features.india_vix:.2f}."
            ],
            missing_data=missing_data,
        )


class MarketRegimeAdvisoryAgent(BaseAdvisoryAgent):
    name = "market_regime_advisory_agent"
    category = "regime"
    required_data = ("ema_fast", "ema_slow", "rsi", "macd_signal", "supertrend")

    def analyze(self, context: MarketContext, features: FeatureSet) -> AdvisorySignal:
        missing_data = [
            item
            for item, value in (
                ("ema_fast", features.ema_fast),
                ("ema_slow", features.ema_slow),
                ("rsi", features.rsi),
                ("macd", features.macd),
                ("macd_signal", features.macd_signal),
                ("supertrend", features.supertrend),
                ("supertrend_direction", features.supertrend_direction),
            )
            if value is None
        ]
        if features.technical_history_count < 35 or missing_data:
            return AdvisorySignal(
                agent_name=self.name,
                category=self.category,
                opinion="regime_warmup",
                confidence=0.0,
                data_status="missing",
                influenced_decision=False,
                reasons=[
                    f"Technical history has {features.technical_history_count}/35 observations; "
                    "market regime remains unclassified."
                ],
                missing_data=["technical_indicator_warmup", *missing_data],
            )
        bullish = (
            features.ema_fast > features.ema_slow
            and features.macd > features.macd_signal
            and features.supertrend_direction == "bullish"
            and features.rsi >= 55
        )
        bearish = (
            features.ema_fast < features.ema_slow
            and features.macd < features.macd_signal
            and features.supertrend_direction == "bearish"
            and features.rsi <= 45
        )
        if bullish:
            opinion = "bullish_trend_regime"
        elif bearish:
            opinion = "bearish_trend_regime"
        elif 45 <= features.rsi <= 55:
            opinion = "range_or_transition_regime"
        else:
            opinion = "mixed_regime"
        missing_data = (
            [] if features.realized_volatility_pct is not None else ["realized_volatility_warmup"]
        )
        return AdvisorySignal(
            agent_name=self.name,
            category=self.category,
            opinion=opinion,
            confidence=60.0 if bullish or bearish else 45.0,
            data_status="complete" if not missing_data else "partial",
            influenced_decision=False,
            reasons=[
                f"EMA fast={features.ema_fast:.2f}, EMA slow={features.ema_slow:.2f}, "
                f"RSI={features.rsi:.2f}, MACD={features.macd:.2f}, "
                f"signal={features.macd_signal:.2f}, "
                f"SuperTrend direction={features.supertrend_direction}, "
                f"realized volatility={_fmt(features.realized_volatility_pct)}%."
            ],
            missing_data=missing_data,
        )


class SupportResistanceAdvisoryAgent(BaseAdvisoryAgent):
    name = "support_resistance_advisory_agent"
    category = "levels"
    required_data = ("cpr_pivot", "cpr_bottom_central", "cpr_top_central")

    def analyze(self, context: MarketContext, features: FeatureSet) -> AdvisorySignal:
        if (
            features.cpr_pivot is None
            or features.cpr_bottom_central is None
            or features.cpr_top_central is None
        ):
            return self._missing()
        last_price = context.snapshot.last_price
        if last_price > features.cpr_top_central:
            opinion = "price_above_cpr"
        elif last_price < features.cpr_bottom_central:
            opinion = "price_below_cpr"
        else:
            opinion = "price_inside_cpr"
        return AdvisorySignal(
            agent_name=self.name,
            category=self.category,
            opinion=opinion,
            confidence=55.0,
            data_status="partial",
            influenced_decision=False,
            reasons=[
                f"Last price={last_price:.2f}, CPR pivot={features.cpr_pivot:.2f}, "
                f"bottom-central={features.cpr_bottom_central:.2f}, "
                f"top-central={features.cpr_top_central:.2f}."
            ],
            missing_data=["volume_profile_confluence", "swing_level_history"],
        )


class CryptoMarketContextAgent(BaseAdvisoryAgent):
    name = "crypto_market_context_agent"
    category = "crypto"
    required_data = ("delta_crypto_snapshot",)

    def analyze(self, context: MarketContext, features: FeatureSet) -> AdvisorySignal:
        if not features.crypto_context_available:
            return self._missing()
        if not features.crypto_baseline_available:
            return AdvisorySignal(
                agent_name=self.name,
                category=self.category,
                opinion="crypto_baseline_started",
                confidence=35.0,
                data_status="partial",
                influenced_decision=False,
                reasons=[_crypto_context_reason(features, include_changes=False)],
                missing_data=["intraday_crypto_change_history"],
            )
        return AdvisorySignal(
            agent_name=self.name,
            category=self.category,
            opinion=_crypto_context_opinion(features),
            confidence=60.0,
            data_status="partial",
            influenced_decision=False,
            reasons=[_crypto_context_reason(features, include_changes=True)],
            missing_data=["liquidation_feed", "long_short_ratio", "multi_level_depth_history"],
        )


class CryptoFundingAdvisoryAgent(BaseAdvisoryAgent):
    name = "crypto_funding_advisory_agent"
    category = "crypto_funding"
    required_data = ("funding_rate",)

    def analyze(self, context: MarketContext, features: FeatureSet) -> AdvisorySignal:
        funding = features.crypto_funding_rate
        if not features.crypto_context_available or funding is None:
            return self._missing()
        opinion = (
            "funding_positive"
            if funding > 0
            else "funding_negative"
            if funding < 0
            else "funding_neutral"
        )
        return AdvisorySignal(
            agent_name=self.name,
            category=self.category,
            opinion=opinion,
            confidence=55.0,
            data_status="partial",
            influenced_decision=False,
            reasons=[
                f"Funding rate={funding:.6f}, history count="
                f"{features.crypto_funding_history_count}, percentile="
                f"{_fmt(features.crypto_funding_percentile)}; this is context, "
                "not a directional trigger."
            ],
            missing_data=(
                []
                if features.crypto_funding_history_count
                else ["funding_history", "funding_percentile"]
            ),
        )


class CryptoBasisAdvisoryAgent(BaseAdvisoryAgent):
    name = "crypto_basis_advisory_agent"
    category = "crypto_basis"
    required_data = ("mark_price", "spot_price")

    def analyze(self, context: MarketContext, features: FeatureSet) -> AdvisorySignal:
        basis = features.crypto_basis_pct
        if not features.crypto_context_available or basis is None:
            return self._missing()
        opinion = (
            "positive_basis"
            if basis > 0.02
            else "negative_basis"
            if basis < -0.02
            else "flat_basis"
        )
        return AdvisorySignal(
            agent_name=self.name,
            category=self.category,
            opinion=opinion,
            confidence=60.0 if opinion != "flat_basis" else 45.0,
            data_status="partial",
            influenced_decision=False,
            reasons=[f"Mark-versus-spot basis={basis:.6f}%."],
            missing_data=["basis_history", "basis_percentile"],
        )


class CryptoOiTurnoverAdvisoryAgent(BaseAdvisoryAgent):
    name = "crypto_oi_turnover_advisory_agent"
    category = "crypto_flow"
    required_data = ("oi", "turnover", "intraday_crypto_change_history")

    def analyze(self, context: MarketContext, features: FeatureSet) -> AdvisorySignal:
        if not features.crypto_context_available:
            return self._missing("delta_crypto_snapshot")
        if not features.crypto_baseline_available:
            return AdvisorySignal(
                agent_name=self.name,
                category=self.category,
                opinion="crypto_flow_baseline_started",
                confidence=0.0,
                data_status="partial",
                influenced_decision=False,
                reasons=["Stored the first same-day crypto OI and turnover baseline."],
                missing_data=["intraday_crypto_change_history"],
            )
        oi_change = features.crypto_oi_change or 0
        turnover_change = features.crypto_turnover_change or 0.0
        price_change = (
            features.crypto_bounded_return_pct
            if features.crypto_bounded_return_pct is not None
            else features.crypto_session_return_pct
        )
        if price_change is None or abs(price_change) < 0.01:
            opinion = "oi_participation_without_price_direction"
        elif oi_change > 0 and price_change > 0:
            opinion = "bullish_long_build"
        elif oi_change > 0 and price_change < 0:
            opinion = "bearish_short_build"
        elif oi_change < 0 and price_change > 0:
            opinion = "bullish_short_covering"
        elif oi_change < 0 and price_change < 0:
            opinion = "bearish_long_unwind"
        else:
            opinion = "crypto_flow_flat"
        return AdvisorySignal(
            agent_name=self.name,
            category=self.category,
            opinion=opinion,
            confidence=60.0,
            data_status="partial",
            influenced_decision=False,
            reasons=[
                f"Price change={_fmt(price_change)}%, OI change={oi_change}, "
                f"turnover change={turnover_change:.6f}, "
                f"OI history count={features.crypto_oi_history_count}, "
                f"OI percentile={_fmt(features.crypto_oi_percentile)}."
            ],
            missing_data=["liquidation_feed", "long_short_ratio"],
        )


class CryptoDepthImbalanceAdvisoryAgent(BaseAdvisoryAgent):
    name = "crypto_depth_imbalance_advisory_agent"
    category = "crypto_depth"
    required_data = ("best_bid", "best_ask", "bid_quantity", "ask_quantity")

    def analyze(self, context: MarketContext, features: FeatureSet) -> AdvisorySignal:
        imbalance = features.order_book_imbalance
        if not features.crypto_context_available or not features.market_depth_available or imbalance is None:
            return self._missing()
        opinion = (
            "bid_depth_dominant"
            if imbalance > 0.1
            else "ask_depth_dominant"
            if imbalance < -0.1
            else "balanced_top_of_book"
        )
        return AdvisorySignal(
            agent_name=self.name,
            category=self.category,
            opinion=opinion,
            confidence=55.0,
            data_status="partial",
            influenced_decision=False,
            reasons=[
                f"Top-of-book spread={_fmt(features.average_bid_ask_spread_pct)}%, "
                f"depth imbalance={imbalance:.6f}."
            ],
            missing_data=["multi_level_depth_history"],
        )


class CryptoSessionRegimeAdvisoryAgent(BaseAdvisoryAgent):
    name = "crypto_session_regime_advisory_agent"
    category = "crypto_regime"
    required_data = ("session_open", "mark_price")

    def analyze(self, context: MarketContext, features: FeatureSet) -> AdvisorySignal:
        session_return = features.crypto_session_return_pct
        if not features.crypto_context_available or session_return is None:
            return self._missing()
        opinion = (
            "positive_session_regime"
            if session_return > 0.5
            else "negative_session_regime"
            if session_return < -0.5
            else "range_session_regime"
        )
        return AdvisorySignal(
            agent_name=self.name,
            category=self.category,
            opinion=opinion,
            confidence=55.0,
            data_status="partial",
            influenced_decision=False,
            reasons=[f"Session mark return={session_return:.6f}%."],
            missing_data=["session_volatility_history"],
        )


class CryptoCorrelationAdvisoryAgent(BaseAdvisoryAgent):
    name = "crypto_correlation_advisory_agent"
    category = "crypto_cross_asset"
    required_data = ("btc_eth_return_correlation",)

    def analyze(self, context: MarketContext, features: FeatureSet) -> AdvisorySignal:
        correlation = features.crypto_btc_eth_correlation
        if not features.crypto_context_available or correlation is None:
            return self._missing("bounded_btc_eth_mark_history")
        opinion = (
            "btc_eth_high_positive_correlation"
            if correlation >= 0.7
            else "btc_eth_negative_correlation"
            if correlation < 0
            else "btc_eth_mixed_correlation"
        )
        return AdvisorySignal(
            agent_name=self.name,
            category=self.category,
            opinion=opinion,
            confidence=55.0,
            data_status="partial",
            influenced_decision=False,
            reasons=[f"Bounded BTC/ETH return correlation={correlation:.6f}."],
            missing_data=["correlation_regime_history"],
        )


class CryptoTrendAdvisoryAgent(BaseAdvisoryAgent):
    name = "crypto_trend_advisory_agent"
    category = "crypto_trend"
    required_data = ("bounded_mark_history",)

    def analyze(self, context: MarketContext, features: FeatureSet) -> AdvisorySignal:
        trend = features.crypto_bounded_return_pct
        if features.crypto_mark_history_count < 3 or trend is None:
            return self._missing()
        opinion = (
            "positive_short_horizon_trend"
            if trend > 0.05
            else "negative_short_horizon_trend"
            if trend < -0.05
            else "flat_short_horizon_trend"
        )
        return AdvisorySignal(
            agent_name=self.name,
            category=self.category,
            opinion=opinion,
            confidence=55.0,
            data_status="partial",
            influenced_decision=False,
            reasons=[
                f"Bounded mark return={trend:.6f}% across "
                f"{features.crypto_mark_history_count} observations."
            ],
            missing_data=["candle_backed_history", "multi_horizon_trend"],
        )


class CryptoVolatilityAdvisoryAgent(BaseAdvisoryAgent):
    name = "crypto_volatility_advisory_agent"
    category = "crypto_volatility"
    required_data = ("bounded_mark_history",)

    def analyze(self, context: MarketContext, features: FeatureSet) -> AdvisorySignal:
        volatility = features.crypto_bounded_volatility_pct
        if features.crypto_mark_history_count < 3 or volatility is None:
            return self._missing()
        opinion = (
            "elevated_short_horizon_volatility"
            if volatility >= 0.05
            else "quiet_short_horizon_volatility"
            if volatility < 0.01
            else "moderate_short_horizon_volatility"
        )
        return AdvisorySignal(
            agent_name=self.name,
            category=self.category,
            opinion=opinion,
            confidence=55.0,
            data_status="partial",
            influenced_decision=False,
            reasons=[
                f"Bounded return volatility={volatility:.6f}% across "
                f"{features.crypto_mark_history_count} mark observations."
            ],
            missing_data=["candle_backed_history", "volatility_percentile"],
        )


class CryptoCandleTrendAdvisoryAgent(BaseAdvisoryAgent):
    name = "crypto_candle_trend_advisory_agent"
    category = "crypto_candle_trend"
    required_data = ("durable_crypto_candles",)

    def analyze(self, context: MarketContext, features: FeatureSet) -> AdvisorySignal:
        trend = features.crypto_candle_return_pct
        if features.crypto_candle_history_count < 13 or trend is None:
            return self._missing()
        opinion = (
            "positive_candle_trend"
            if trend > 0.2
            else "negative_candle_trend"
            if trend < -0.2
            else "flat_candle_trend"
        )
        return AdvisorySignal(
            agent_name=self.name,
            category=self.category,
            opinion=opinion,
            confidence=60.0,
            data_status="partial",
            influenced_decision=False,
            reasons=[
                f"Durable 12-candle return={trend:.6f}% from "
                f"{features.crypto_candle_history_count} stored candles."
            ],
            missing_data=["multi_session_candle_history"],
        )


class CryptoCandleVolatilityAdvisoryAgent(BaseAdvisoryAgent):
    name = "crypto_candle_volatility_advisory_agent"
    category = "crypto_candle_volatility"
    required_data = ("durable_crypto_candles",)

    def analyze(self, context: MarketContext, features: FeatureSet) -> AdvisorySignal:
        volatility = features.crypto_candle_volatility_pct
        if features.crypto_candle_history_count < 13 or volatility is None:
            return self._missing()
        opinion = (
            "elevated_candle_volatility"
            if volatility >= 0.15
            else "quiet_candle_volatility"
            if volatility < 0.05
            else "moderate_candle_volatility"
        )
        return AdvisorySignal(
            agent_name=self.name,
            category=self.category,
            opinion=opinion,
            confidence=60.0,
            data_status="partial",
            influenced_decision=False,
            reasons=[
                f"Durable candle return volatility={volatility:.6f}% from "
                f"{features.crypto_candle_history_count} stored candles."
            ],
            missing_data=["multi_session_candle_history", "volatility_percentile"],
        )


class CryptoMultiLevelDepthAdvisoryAgent(BaseAdvisoryAgent):
    name = "crypto_multi_level_depth_advisory_agent"
    category = "crypto_depth"
    required_data = ("top15_order_book",)

    def analyze(self, context: MarketContext, features: FeatureSet) -> AdvisorySignal:
        imbalance = features.crypto_top15_depth_imbalance
        if not features.crypto_top15_depth_available or imbalance is None:
            return self._missing()
        opinion = (
            "top15_bid_depth_dominant"
            if imbalance > 0.1
            else "top15_ask_depth_dominant"
            if imbalance < -0.1
            else "top15_depth_balanced"
        )
        return AdvisorySignal(
            agent_name=self.name,
            category=self.category,
            opinion=opinion,
            confidence=60.0,
            data_status="partial",
            influenced_decision=False,
            reasons=[
                f"Top-15 bid quantity={features.crypto_top15_bid_quantity:.6f}, "
                f"ask quantity={features.crypto_top15_ask_quantity:.6f}, "
                f"imbalance={imbalance:.6f}."
            ],
            missing_data=["full_order_book", "order_book_checksum"],
        )


class CryptoTradeFlowAdvisoryAgent(BaseAdvisoryAgent):
    name = "crypto_trade_flow_advisory_agent"
    category = "crypto_trade_flow"
    required_data = ("public_trades",)

    def analyze(self, context: MarketContext, features: FeatureSet) -> AdvisorySignal:
        imbalance = features.crypto_trade_flow_imbalance
        if not features.crypto_trade_flow_available or imbalance is None:
            return self._missing()
        opinion = (
            "aggressive_buy_flow"
            if imbalance > 0.1
            else "aggressive_sell_flow"
            if imbalance < -0.1
            else "balanced_aggressive_flow"
        )
        return AdvisorySignal(
            agent_name=self.name,
            category=self.category,
            opinion=opinion,
            confidence=60.0,
            data_status="partial",
            influenced_decision=False,
            reasons=[
                f"Aggressive buy volume={features.crypto_aggressive_buy_volume:.6f}, "
                f"sell volume={features.crypto_aggressive_sell_volume:.6f}, "
                f"imbalance={imbalance:.6f} over "
                f"{features.crypto_trade_flow_window_seconds}s."
            ],
            missing_data=[],
        )


class CryptoExchangeHealthAdvisoryAgent(BaseAdvisoryAgent):
    name = "crypto_exchange_health_advisory_agent"
    category = "crypto_exchange_health"

    def analyze(self, context: MarketContext, features: FeatureSet) -> AdvisorySignal:
        status = features.crypto_exchange_status
        event = features.crypto_exchange_event
        if not status:
            return self._missing("delta_system_status")
        if status == "live":
            opinion = "exchange_operational"
            confidence = 80.0
        elif status in {"degraded_mode", "api_fallback"}:
            opinion = "exchange_degraded"
            confidence = 85.0
        else:
            opinion = "exchange_unavailable_or_maintenance"
            confidence = 90.0
        return AdvisorySignal(
            agent_name=self.name,
            category=self.category,
            opinion=opinion,
            confidence=confidence,
            data_status="complete",
            influenced_decision=False,
            reasons=[
                f"Delta system status={status}, event={event or 'unknown'}.",
                "Exchange health is advisory-only and does not change paper execution.",
            ],
        )


class CryptoLongShortRatioAdvisoryAgent(BaseAdvisoryAgent):
    name = "crypto_long_short_ratio_advisory_agent"
    category = "crypto_positioning"

    def analyze(self, context: MarketContext, features: FeatureSet) -> AdvisorySignal:
        long_ratio = features.crypto_long_account_ratio
        short_ratio = features.crypto_short_account_ratio
        if long_ratio is None or short_ratio is None:
            return self._missing("bybit_long_short_account_ratio")
        opinion = (
            "long_accounts_crowded"
            if long_ratio >= 0.60
            else "short_accounts_crowded"
            if short_ratio >= 0.60
            else "account_positioning_balanced"
        )
        return AdvisorySignal(
            agent_name=self.name,
            category=self.category,
            opinion=opinion,
            confidence=60.0,
            data_status="complete",
            influenced_decision=False,
            reasons=[
                f"Bybit account positioning: long={long_ratio:.4f}, short={short_ratio:.4f}.",
                "Cross-exchange positioning is context and is not treated as Delta order flow.",
            ],
        )


class CryptoLiquidationAdvisoryAgent(BaseAdvisoryAgent):
    name = "crypto_liquidation_advisory_agent"
    category = "crypto_liquidation"

    def analyze(self, context: MarketContext, features: FeatureSet) -> AdvisorySignal:
        long_notional = features.crypto_long_liquidation_notional
        short_notional = features.crypto_short_liquidation_notional
        if long_notional is None or short_notional is None:
            return self._missing("bybit_liquidation_stream")
        total = long_notional + short_notional
        if total <= 0:
            opinion = "no_recent_liquidations"
        elif long_notional / total >= 0.65:
            opinion = "long_liquidation_stress"
        elif short_notional / total >= 0.65:
            opinion = "short_liquidation_squeeze"
        else:
            opinion = "mixed_liquidation_flow"
        return AdvisorySignal(
            agent_name=self.name,
            category=self.category,
            opinion=opinion,
            confidence=65.0 if total > 0 else 40.0,
            data_status="complete",
            influenced_decision=False,
            reasons=[
                f"Bybit liquidation notional over "
                f"{features.crypto_liquidation_window_seconds}s: "
                f"long={long_notional:.2f}, short={short_notional:.2f}.",
                "This is cross-exchange stress context and cannot trigger a Delta paper trade.",
            ],
        )



class AdvisoryOpinionMemory:
    def __init__(self, *, history_limit: int = 20) -> None:
        if history_limit <= 0:
            raise ValueError("Advisory opinion history limit must be greater than zero.")
        self.history_limit = history_limit
        self._history: dict[str, list[dict[str, str]]] = {}

    def prime(self, observations: list[dict]) -> None:
        for observation in observations:
            opinions = {
                str(signal["agent_name"]): str(signal["opinion"])
                for signal in observation.get("advisory_signals", [])
                if signal.get("data_status") != "missing"
                and signal.get("agent_name") != "short_term_advisory_memory"
            }
            self._append(str(observation["symbol"]), opinions)

    def observe(self, symbol: str, signals: list[AdvisorySignal]) -> AdvisorySignal:
        opinions = {
            signal.agent_name: signal.opinion
            for signal in signals
            if signal.data_status != "missing"
        }
        history = self._history.setdefault(symbol, [])
        previous = history[-1] if history else None
        self._append(symbol, opinions)
        if previous is None:
            return AdvisorySignal(
                agent_name="short_term_advisory_memory",
                category="memory",
                opinion="short_term_memory_started",
                confidence=0.0,
                data_status="partial",
                influenced_decision=False,
                reasons=["Stored the first advisory opinion set for short-term comparison."],
                missing_data=["prior_advisory_observation", "long_term_memory"],
            )
        shared_agents = sorted(set(previous) & set(opinions))
        if not shared_agents:
            return AdvisorySignal(
                agent_name="short_term_advisory_memory",
                category="memory",
                opinion="no_shared_advisory_evidence",
                confidence=0.0,
                data_status="partial",
                influenced_decision=False,
                reasons=["No comparable advisory opinions are available in the recent window."],
                missing_data=["comparable_advisory_evidence", "long_term_memory"],
            )
        unchanged = sum(previous[agent] == opinions[agent] for agent in shared_agents)
        stability_pct = (unchanged / len(shared_agents)) * 100
        opinion = (
            "advisory_evidence_stable"
            if stability_pct >= 80
            else "advisory_evidence_shifting"
            if stability_pct <= 40
            else "advisory_evidence_mixed"
        )
        return AdvisorySignal(
            agent_name="short_term_advisory_memory",
            category="memory",
            opinion=opinion,
            confidence=round(stability_pct, 2),
            data_status="partial",
            influenced_decision=False,
            reasons=[
                f"Compared {len(shared_agents)} advisory opinions with the prior observation; "
                f"{stability_pct:.2f}% are unchanged. This is descriptive only."
            ],
            missing_data=["long_term_memory"],
        )

    def _append(self, symbol: str, opinions: dict[str, str]) -> None:
        history = self._history.setdefault(symbol, [])
        history.append(opinions)
        del history[:-self.history_limit]


_CONTEXT_CATEGORIES = {
    "macro",
    "news",
    "memory",
    "historical_context",
    "crypto",
    "crypto_funding",
    "crypto_basis",
    "crypto_cross_asset",
    "crypto_positioning",
    "crypto_liquidation",
}
_REGIME_CATEGORIES = {
    "volatility",
    "regime",
    "crypto_regime",
    "crypto_volatility",
    "crypto_candle_volatility",
}
_HEALTH_CATEGORIES = {"crypto_exchange_health"}
_CONFIRMATORY_CATEGORIES = {
    "options",
    "breadth",
    "liquidity",
    "levels",
    "crypto_depth",
}


def _agent_role(agent_name: str, category: str) -> str:
    if category in _CONTEXT_CATEGORIES:
        return "context"
    if category in _REGIME_CATEGORIES:
        return "regime"
    if category in _HEALTH_CATEGORIES:
        return "health"
    if category in {"risk", "confidence", "collaboration", "strategy"}:
        return category
    if category in _CONFIRMATORY_CATEGORIES:
        return "confirmatory"
    return "directional"


def _evidence_family(agent_name: str, category: str) -> str:
    if category in {"trend", "crypto_trend", "crypto_candle_trend"}:
        return "price_trend"
    if category in {"price_action", "price_pattern"}:
        return "price_action"
    if category in {"volatility", "crypto_volatility", "crypto_candle_volatility"}:
        return "volatility_regime"
    if category in {"regime", "crypto_regime"}:
        return "market_regime"
    if category in {"crypto_depth", "order_flow"}:
        return "order_book"
    if category == "crypto_trade_flow":
        return "trade_flow"
    if category == "crypto_flow":
        return "participation"
    if category in {"options"}:
        return "derivatives_positioning"
    if category in {"liquidity", "levels"}:
        return "location_liquidity"
    if category == "breadth":
        return "market_breadth"
    if category in {"crypto_funding", "crypto_basis", "crypto_positioning"}:
        return "carry_crowding"
    if category == "crypto_liquidation":
        return "liquidation"
    if category == "crypto_cross_asset":
        return "cross_asset"
    if category == "crypto_exchange_health":
        return "market_health"
    if category in {"macro", "news"}:
        return "external_context"
    return category or agent_name


def _opinion_direction(opinion: str) -> str:
    value = opinion.lower()
    bullish_terms = (
        "bullish",
        "bid_depth_dominant",
        "buy_dominant",
        "aggressive_buy_flow",
        "short_covering",
    )
    bearish_terms = (
        "bearish",
        "ask_depth_dominant",
        "sell_dominant",
        "aggressive_sell_flow",
        "long_unwind",
    )
    if any(term in value for term in bullish_terms):
        return "bullish"
    if any(term in value for term in bearish_terms):
        return "bearish"
    return "neutral"


def _normalize_advisory_signal(
    agent: BaseAdvisoryAgent,
    signal: AdvisorySignal,
) -> AdvisorySignal:
    role = _agent_role(signal.agent_name, signal.category)
    family = _evidence_family(signal.agent_name, signal.category)
    data_quality = {
        "complete": 1.0,
        "partial": 0.65,
        "missing": 0.0,
    }.get(signal.data_status, 0.35)
    direction = (
        _opinion_direction(signal.opinion)
        if role in {"directional", "confirmatory"}
        else "neutral"
    )
    raw_confidence = min(max(signal.confidence, 0.0), 100.0)
    confidence = (
        min(raw_confidence, data_quality * 100)
        if role in {"directional", "confirmatory"}
        else raw_confidence
    )
    return replace(
        signal,
        confidence=round(confidence, 2),
        role=role,
        evidence_family=family,
        direction=direction,
        strength=round(confidence / 100, 3) if direction != "neutral" else 0.0,
        data_quality=data_quality,
        freshness="missing" if signal.data_status == "missing" else "current",
        required_inputs=list(getattr(agent, "required_data", ())),
        evidence_ids=[f"{family}:{signal.agent_name}"],
    )


class AdvisoryCollaborationAgent:
    name = "advisory_collaboration_bus"
    category = "collaboration"

    _bullish_terms = (
        "bullish",
        "bid_depth_dominant",
        "buy_dominant",
        "aggressive_buy_flow",
        "short_covering",
    )
    _bearish_terms = (
        "bearish",
        "ask_depth_dominant",
        "sell_dominant",
        "aggressive_sell_flow",
        "long_unwind",
    )

    def __init__(self, reliability_weights: dict[str, float] | None = None) -> None:
        self.reliability_weights = reliability_weights or {}

    def update_reliability(self, reliability_weights: dict[str, float]) -> None:
        self.reliability_weights = reliability_weights

    def analyze(self, signals: list[AdvisorySignal]) -> AdvisorySignal:
        family_members: dict[str, list[tuple[AdvisorySignal, str]]] = {}
        abstained = 0
        for signal in signals:
            direction = self._direction(signal)
            if direction is None:
                abstained += 1
            else:
                family = (
                    signal.evidence_family
                    if signal.evidence_family != "unclassified"
                    else _evidence_family(signal.agent_name, signal.category)
                )
                family_members.setdefault(family, []).append((signal, direction))

        directional: dict[str, str] = {}
        family_agents: dict[str, list[str]] = {}
        for family, members in family_members.items():
            bullish_weight = sum(
                self.reliability_weights.get(signal.agent_name, 1.0)
                for signal, direction in members
                if direction == "bullish"
            )
            bearish_weight = sum(
                self.reliability_weights.get(signal.agent_name, 1.0)
                for signal, direction in members
                if direction == "bearish"
            )
            family_agents[family] = sorted(signal.agent_name for signal, _ in members)
            if bullish_weight > bearish_weight:
                directional[family] = "bullish"
            elif bearish_weight > bullish_weight:
                directional[family] = "bearish"
            else:
                abstained += 1

        bullish = sorted(name for name, value in directional.items() if value == "bullish")
        bearish = sorted(name for name, value in directional.items() if value == "bearish")
        evidence_count = len(directional)
        total_count = len(signals)
        coverage = (evidence_count / total_count * 100) if total_count else 0.0
        bullish_weight = sum(
            max(
                self.reliability_weights.get(agent_name, 1.0)
                for agent_name in family_agents[name]
            )
            for name in bullish
        )
        bearish_weight = sum(
            max(
                self.reliability_weights.get(agent_name, 1.0)
                for agent_name in family_agents[name]
            )
            for name in bearish
        )
        directional_weight = bullish_weight + bearish_weight

        if bullish and bearish:
            opinion = "directional_contradiction"
            confidence = abs(bullish_weight - bearish_weight) / directional_weight * 100
        elif bullish:
            opinion = "bullish_consensus"
            confidence = 100.0
        elif bearish:
            opinion = "bearish_consensus"
            confidence = 100.0
        else:
            opinion = "no_directional_consensus"
            confidence = 0.0

        reasons = [
            f"Directional families: bullish={len(bullish)}, bearish={len(bearish)}, "
            f"abstained_or_neutral={abstained}, coverage={coverage:.2f}%.",
            f"Bounded replay family weights: bullish={bullish_weight:.2f}, "
            f"bearish={bearish_weight:.2f}, weighted_agents="
            f"{sum(agent in self.reliability_weights for agents in family_agents.values() for agent in agents)}.",
        ]
        if bullish:
            reasons.append("Bullish evidence families: " + ", ".join(bullish) + ".")
        if bearish:
            reasons.append("Bearish evidence families: " + ", ".join(bearish) + ".")
        reasons.append(
            "Collaboration output is descriptive only and cannot change confidence, "
            "position sizing, approval, or execution."
        )
        return AdvisorySignal(
            agent_name=self.name,
            category=self.category,
            opinion=opinion,
            confidence=round(confidence, 2),
            data_status="complete" if evidence_count else "partial",
            influenced_decision=False,
            reasons=reasons,
            missing_data=[] if evidence_count else ["directional_agent_evidence"],
            role="context",
            evidence_family="collaboration",
            direction=(
                "bullish"
                if opinion == "bullish_consensus"
                else "bearish"
                if opinion == "bearish_consensus"
                else "neutral"
            ),
            strength=round(abs(bullish_weight - bearish_weight), 3),
            data_quality=round(coverage / 100, 3),
            evidence_ids=sorted(family_members),
        )

    def _direction(self, signal: AdvisorySignal) -> str | None:
        if signal.data_status == "missing":
            return None
        role = (
            signal.role
            if signal.evidence_family != "unclassified"
            else _agent_role(signal.agent_name, signal.category)
        )
        if role not in {"directional", "confirmatory"}:
            return None
        if signal.direction in {"bullish", "bearish"}:
            return signal.direction
        opinion = signal.opinion.lower()
        if any(term in opinion for term in self._bullish_terms):
            return "bullish"
        if any(term in opinion for term in self._bearish_terms):
            return "bearish"
        return None


class MetaStrategyAdvisoryAgent:
    name = "meta_strategy_advisory_agent"
    category = "strategy"

    def analyze(
        self,
        features: FeatureSet,
        signals: list[AdvisorySignal],
        collaboration: AdvisorySignal,
    ) -> AdvisorySignal:
        opinions = {signal.opinion for signal in signals}
        is_crypto = features.crypto_context_available
        direction = (
            "bullish"
            if collaboration.opinion == "bullish_consensus"
            else "bearish"
            if collaboration.opinion == "bearish_consensus"
            else None
        )
        regime_direction = (
            "bullish"
            if opinions & {"bullish_trend_regime", "positive_session_regime"}
            else "bearish"
            if opinions & {"bearish_trend_regime", "negative_session_regime"}
            else None
        )
        transitional = bool(
            opinions
            & {
                "range_or_transition_regime",
                "mixed_regime_evidence",
                "neutral_session_regime",
            }
        )
        missing_data = []
        if collaboration.opinion == "directional_contradiction":
            opinion = "no_trade_directional_contradiction"
        elif direction is None:
            opinion = "no_trade_insufficient_consensus"
            missing_data.append("directional_consensus")
        elif regime_direction and regime_direction != direction:
            opinion = "no_trade_regime_conflict"
        elif transitional:
            opinion = (
                f"crypto_{direction}_breakout_watch"
                if is_crypto
                else f"index_{direction}_breakout_watch"
            )
        elif regime_direction == direction:
            opinion = (
                f"crypto_{direction}_momentum_watch"
                if is_crypto
                else f"futures_{direction}_momentum_watch"
            )
        else:
            opinion = (
                f"crypto_{direction}_setup_watch"
                if is_crypto
                else f"index_{direction}_setup_watch"
            )
            missing_data.append("validated_market_regime")

        return AdvisorySignal(
            agent_name=self.name,
            category=self.category,
            opinion=opinion,
            confidence=collaboration.confidence,
            data_status="partial" if missing_data else collaboration.data_status,
            influenced_decision=False,
            reasons=[
                f"Selected advisory family from consensus={collaboration.opinion}, "
                f"regime={regime_direction or ('transition' if transitional else 'unknown')}, "
                f"market={'crypto' if is_crypto else 'indian'}.",
                "Meta-strategy output is watchlist-only and cannot create or modify a trade.",
            ],
            missing_data=missing_data,
        )


class AdvisoryRiskCapitalAgent:
    name = "advisory_risk_capital_agent"
    category = "risk"

    def analyze(
        self,
        features: FeatureSet,
        meta_strategy: AdvisorySignal,
    ) -> AdvisorySignal:
        is_crypto = features.crypto_context_available
        blocking = []
        caution = []
        missing_data = []

        if meta_strategy.opinion.startswith("no_trade_"):
            blocking.append("meta_strategy_selected_no_trade")
        if is_crypto:
            if features.crypto_funding_rate is None:
                missing_data.append("crypto_funding_rate")
            elif abs(features.crypto_funding_rate) > 0.05:
                blocking.append("crypto_funding_limit_exceeded")
            if features.average_bid_ask_spread_pct is None:
                missing_data.append("crypto_bid_ask_spread")
            elif features.average_bid_ask_spread_pct > 0.10:
                blocking.append("crypto_spread_limit_exceeded")
            if (
                features.crypto_bounded_volatility_pct is not None
                and features.crypto_bounded_volatility_pct > 1.5
            ):
                caution.append("elevated_short_horizon_crypto_volatility")
        else:
            if features.intraday_range_pct > 1.4:
                blocking.append("wide_intraday_range")
            elif features.intraday_range_pct > 1.0:
                caution.append("expanding_intraday_range")
            if features.india_vix <= 0:
                missing_data.append("india_vix")
            elif features.india_vix > 18:
                blocking.append("volatility_expansion")

        if blocking:
            opinion = "risk_blocked"
            allocation_pct = 0.0
        elif caution or missing_data:
            opinion = "risk_reduced"
            allocation_pct = 12.5
        else:
            opinion = "risk_standard"
            allocation_pct = 25.0

        reasons = [
            f"Advisory paper allocation cap={allocation_pct:.1f}%; "
            f"blocking={blocking or ['none']}; caution={caution or ['none']}.",
            "Allocation is descriptive only and cannot change actual paper or live capital.",
        ]
        return AdvisorySignal(
            agent_name=self.name,
            category=self.category,
            opinion=opinion,
            confidence=100.0 if blocking else 75.0 if caution or missing_data else 85.0,
            data_status="partial" if missing_data else "complete",
            influenced_decision=False,
            reasons=reasons,
            missing_data=missing_data,
        )


class AdvisoryConfidenceAgent:
    name = "advisory_confidence_agent"
    category = "confidence"

    def analyze(
        self,
        signals: list[AdvisorySignal],
        collaboration: AdvisorySignal,
        meta_strategy: AdvisorySignal,
        risk_capital: AdvisorySignal,
    ) -> AdvisorySignal:
        evidence_signals = [
            signal
            for signal in signals
            if signal.agent_name
            not in {
                collaboration.agent_name,
                meta_strategy.agent_name,
                risk_capital.agent_name,
            }
        ]
        completeness = (
            sum(signal.data_status == "complete" for signal in evidence_signals)
            / len(evidence_signals)
            * 100
            if evidence_signals
            else 0.0
        )
        no_trade = (
            meta_strategy.opinion.startswith("no_trade_")
            or risk_capital.opinion == "risk_blocked"
        )
        regime_fit = (
            0.0
            if no_trade
            else 100.0
            if "_momentum_watch" in meta_strategy.opinion
            else 75.0
            if "_breakout_watch" in meta_strategy.opinion
            else 50.0
        )
        final_score = (
            collaboration.confidence * 0.5
            + completeness * 0.3
            + regime_fit * 0.2
        )
        opinion = (
            "no_trade_confidence"
            if no_trade
            else "high_advisory_confidence"
            if final_score >= 75
            else "moderate_advisory_confidence"
            if final_score >= 50
            else "low_advisory_confidence"
        )
        missing_data = sorted(
            {
                item
                for signal in evidence_signals
                for item in signal.missing_data
            }
        )
        return AdvisorySignal(
            agent_name=self.name,
            category=self.category,
            opinion=opinion,
            confidence=round(final_score, 2),
            data_status="partial" if missing_data else "complete",
            influenced_decision=False,
            reasons=[
                f"Advisory score={final_score:.2f}: agreement="
                f"{collaboration.confidence:.2f} (50%), evidence completeness="
                f"{completeness:.2f} (30%), regime fit={regime_fit:.2f} (20%).",
                "This score is observational and is not the paper-trade confidence.",
            ],
            missing_data=missing_data,
        )


class AdvisoryEngine:
    def __init__(
        self,
        agents: list[BaseAdvisoryAgent] | None = None,
        *,
        reliability_weights: dict[str, float] | None = None,
    ) -> None:
        self.agents = agents or [
            ExpiryBehaviorAgent(),
            LiquidityAgent(),
            SmartMoneyOiAgent(),
            GreeksAvailabilityAgent(),
            SectorRotationAgent(),
            IntermarketAgent(),
            SentimentAgent(),
            HistoricalAnalogAgent(),
            MicrostructureAgent(),
            QuantFactorAdvisoryAgent(),
            HistoricalEodContextAdvisoryAgent(),
            CandlestickPsychologyAdvisoryAgent(),
            ChartPatternAdvisoryAgent(),
            FractalPatternAdvisoryAgent(),
            LiquidityHuntAdvisoryAgent(),
            TechnicalTrendAdvisoryAgent(),
            VolatilityRegimeAdvisoryAgent(),
            MarketRegimeAdvisoryAgent(),
            SupportResistanceAdvisoryAgent(),
        ]
        self.memory = AdvisoryOpinionMemory()
        self.collaboration = AdvisoryCollaborationAgent(reliability_weights)
        self.meta_strategy = MetaStrategyAdvisoryAgent()
        self.risk_capital = AdvisoryRiskCapitalAgent()
        self.advisory_confidence = AdvisoryConfidenceAgent()

    def analyze(self, context: MarketContext, features: FeatureSet) -> list[AdvisorySignal]:
        signals = [
            _normalize_advisory_signal(agent, agent.analyze(context, features))
            for agent in self.agents
        ]
        collaboration = self.collaboration.analyze(signals)
        signals.append(collaboration)
        meta_strategy = _normalize_advisory_signal(
            self.meta_strategy,
            self.meta_strategy.analyze(features, signals, collaboration),
        )
        signals.append(meta_strategy)
        risk_capital = _normalize_advisory_signal(
            self.risk_capital,
            self.risk_capital.analyze(features, meta_strategy),
        )
        signals.append(risk_capital)
        signals.append(
            _normalize_advisory_signal(
                self.advisory_confidence,
                self.advisory_confidence.analyze(
                    signals,
                    collaboration,
                    meta_strategy,
                    risk_capital,
                ),
            )
        )
        signals.append(
            _normalize_advisory_signal(
                self.memory,
                self.memory.observe(features.symbol, signals),
            )
        )
        return signals

    def prime(self, observations: list[dict]) -> None:
        self.memory.prime(observations)

    def update_reliability(self, performance_summary: dict) -> None:
        self.collaboration.update_reliability(
            advisory_reliability_weights(performance_summary)
        )


class CryptoAdvisoryEngine(AdvisoryEngine):
    def __init__(self) -> None:
        super().__init__(
            agents=[
                CryptoMarketContextAgent(),
                CryptoFundingAdvisoryAgent(),
                CryptoBasisAdvisoryAgent(),
                CryptoOiTurnoverAdvisoryAgent(),
                CryptoDepthImbalanceAdvisoryAgent(),
                CryptoSessionRegimeAdvisoryAgent(),
                CryptoCorrelationAdvisoryAgent(),
                CryptoTrendAdvisoryAgent(),
                CryptoVolatilityAdvisoryAgent(),
                CryptoCandleTrendAdvisoryAgent(),
                CryptoCandleVolatilityAdvisoryAgent(),
                CryptoMultiLevelDepthAdvisoryAgent(),
                CryptoTradeFlowAdvisoryAgent(),
                CryptoExchangeHealthAdvisoryAgent(),
                CryptoLongShortRatioAdvisoryAgent(),
                CryptoLiquidationAdvisoryAgent(),
            ]
        )


def advisory_reliability_weights(
    performance_summary: dict,
    *,
    minimum_scored: int = 20,
) -> dict[str, float]:
    weights = {}
    for agent_name, metrics in performance_summary.get("agents", {}).items():
        scored = int(metrics.get("scored") or 0)
        accuracy = metrics.get("accuracy_pct")
        if scored < minimum_scored or accuracy is None:
            continue
        weights[str(agent_name)] = round(
            max(0.5, min(1.5, 0.5 + float(accuracy) / 100)),
            3,
        )
    return weights


def _crypto_context_opinion(features: FeatureSet) -> str:
    if (features.crypto_basis_pct or 0.0) > 0.05 and (features.crypto_oi_change or 0) > 0:
        return "positive_basis_with_oi_build"
    if (features.crypto_basis_pct or 0.0) < -0.05 and (features.crypto_oi_change or 0) > 0:
        return "negative_basis_with_oi_build"
    return "crypto_context_monitor"


def _crypto_context_reason(features: FeatureSet, *, include_changes: bool) -> str:
    reason = (
        f"Basis={_fmt(features.crypto_basis_pct)}%, funding={_fmt(features.crypto_funding_rate)}, "
        f"OI={features.crypto_oi}, turnover={_fmt(features.crypto_turnover)}, "
        f"depth imbalance={_fmt(features.order_book_imbalance)}."
    )
    if not include_changes:
        return reason
    return (
        reason
        + " Changes from first daily snapshot: "
        + f"basis={_fmt(features.crypto_basis_change_pct)}%, "
        + f"funding={_fmt(features.crypto_funding_rate_change)}, "
        + f"OI={features.crypto_oi_change}, turnover={_fmt(features.crypto_turnover_change)}, "
        + f"depth imbalance={_fmt(features.crypto_depth_imbalance_change)}."
    )


def _fmt(value: float | None) -> str:
    return "missing" if value is None else f"{value:.6f}"


