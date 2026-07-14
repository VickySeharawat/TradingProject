from __future__ import annotations

from trading_ai.models import (
    Bias,
    FeatureSet,
    MarketContext,
    RiskLevel,
    Strategy,
    TradeLeg,
    TradeRecommendation,
)


class MaTrendPullbackStrategy:
    min_history = 44

    def recommend(
        self,
        features: FeatureSet,
        context: MarketContext,
        *,
        crypto: bool = False,
    ) -> TradeRecommendation:
        direction, trigger, position_action = self._signal(features, context)
        legs = []
        if direction in {Bias.BULLISH, Bias.BEARISH}:
            legs = [
                TradeLeg(
                    symbol=features.symbol,
                    side="BUY" if direction == Bias.BULLISH else "SELL",
                    quantity=1,
                )
            ]
        reasons = [
            "Deterministic EMA 9/21/44, MACD crossover, RSI recovery strategy.",
        ]
        if trigger:
            reasons.append(trigger)
        rejected = [] if legs else ["MA trend pullback entry conditions are not aligned."]
        return TradeRecommendation(
            symbol=features.symbol,
            strategy=Strategy.MA_TREND_PULLBACK,
            direction=direction,
            legs=legs,
            confidence=80.0 if legs else 0.0,
            risk_level=RiskLevel.MODERATE,
            position_size=0.0,
            reasons=reasons,
            agent_consensus={"ma_trend_pullback_strategy": direction.value},
            execution_mode="PAPER_CRYPTO" if crypto else "PAPER",
            approved=False,
            rejected_reasons=rejected,
            position_action=position_action,
        )

    def _signal(
        self,
        features: FeatureSet,
        context: MarketContext,
    ) -> tuple[Bias, str | None, str]:
        values = (
            features.ema_9,
            features.ema_21,
            features.ema_44,
            features.rsi,
            features.previous_rsi,
            features.macd,
            features.macd_signal,
            features.previous_macd,
            features.previous_macd_signal,
            features.previous_close,
        )
        if features.technical_history_count < self.min_history or any(
            value is None for value in values
        ):
            return Bias.NO_TRADE, None, "OPEN"

        snapshot = context.snapshot
        bullish_trend = (
            snapshot.last_price > features.ema_9 > features.ema_21 > features.ema_44
        )
        bearish_trend = (
            snapshot.last_price < features.ema_9 < features.ema_21 < features.ema_44
        )
        bullish_cross = (
            features.previous_macd <= features.previous_macd_signal
            and features.macd > features.macd_signal
        )
        bearish_cross = (
            features.previous_macd >= features.previous_macd_signal
            and features.macd < features.macd_signal
        )
        bullish_rsi_recovery = features.previous_rsi < 40 <= features.rsi
        bearish_rsi_reversal = features.previous_rsi > 60 >= features.rsi
        bullish_reentry = (
            features.previous_close <= features.ema_44
            and snapshot.close > features.ema_44
        )
        bearish_reentry = (
            features.previous_close >= features.ema_44
            and snapshot.close < features.ema_44
        )

        if bullish_trend and bullish_cross and bullish_rsi_recovery:
            return (
                Bias.BULLISH,
                "Bullish trend with MACD crossover and RSI recovery above 40.",
                "OPEN",
            )
        if bearish_trend and bearish_cross and bearish_rsi_reversal:
            return (
                Bias.BEARISH,
                "Bearish trend with MACD crossover and RSI reversal below 60.",
                "OPEN",
            )
        if bullish_trend and bullish_reentry:
            return (
                Bias.BULLISH,
                "Bullish trend re-entry after price touched EMA 44; average the existing long.",
                "AVERAGE",
            )
        if bearish_trend and bearish_reentry:
            return (
                Bias.BEARISH,
                "Bearish trend re-entry after price touched EMA 44; average the existing short.",
                "AVERAGE",
            )
        return Bias.NO_TRADE, None, "OPEN"
