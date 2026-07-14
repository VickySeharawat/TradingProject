from __future__ import annotations

from dataclasses import replace

from trading_ai.models import (
    Bias,
    FeatureSet,
    RiskLevel,
    Strategy,
    TradeLeg,
    TradeRecommendation,
)


class CryptoPaperStrategy:
    def recommend(self, features: FeatureSet) -> TradeRecommendation:
        rejected_reasons = []
        if not features.crypto_context_available:
            rejected_reasons.append("Crypto market context is unavailable.")
        if not features.crypto_baseline_available:
            rejected_reasons.append("Crypto intraday baseline is still warming up.")
        if features.crypto_funding_rate is None:
            rejected_reasons.append("Crypto funding rate is unavailable.")
        if features.crypto_oi_change is None:
            rejected_reasons.append("Crypto OI change is unavailable.")
        if features.crypto_turnover_change is None:
            rejected_reasons.append("Crypto turnover change is unavailable.")
        if not features.market_depth_available:
            rejected_reasons.append("Crypto top-of-book depth is unavailable.")

        direction = self._direction(features)
        if direction == Bias.NO_TRADE:
            rejected_reasons.append(
                "Crypto basis, OI, and top-of-book imbalance do not align."
            )

        side = "BUY" if direction == Bias.BULLISH else "SELL"
        legs = (
            [TradeLeg(symbol=features.symbol, side=side, quantity=1)]
            if direction in {Bias.BULLISH, Bias.BEARISH}
            else []
        )
        return TradeRecommendation(
            symbol=features.symbol,
            strategy=Strategy.CRYPTO_PERPETUAL_MOMENTUM,
            direction=direction,
            legs=legs,
            confidence=70.0 if legs else 0.0,
            risk_level=RiskLevel.MODERATE,
            position_size=0.0,
            reasons=[
                "Crypto paper strategy requires aligned basis, rising OI, and top-of-book imbalance."
            ],
            agent_consensus={"crypto_paper_strategy": direction.value},
            execution_mode="PAPER_CRYPTO",
            approved=False,
            rejected_reasons=rejected_reasons,
        )

    @staticmethod
    def _direction(features: FeatureSet) -> Bias:
        basis = features.crypto_basis_pct
        oi_change = features.crypto_oi_change
        imbalance = features.order_book_imbalance
        if basis is None or oi_change is None or imbalance is None or oi_change <= 0:
            return Bias.NO_TRADE
        if basis > 0.02 and imbalance > 0.10:
            return Bias.BULLISH
        if basis < -0.02 and imbalance < -0.10:
            return Bias.BEARISH
        return Bias.NO_TRADE


class CryptoRiskGate:
    max_abs_funding_rate = 0.05
    max_spread_pct = 0.10
    paper_position_size = 0.25

    def evaluate(
        self,
        recommendation: TradeRecommendation,
        features: FeatureSet,
    ) -> TradeRecommendation:
        rejected_reasons = list(recommendation.rejected_reasons)
        advisory_notes: list[str] = []
        strategy_profile_trend = recommendation.agent_consensus.get(
            "StrategyProfileTrend"
        ) in {"bullish", "bearish"}
        funding_rate = features.crypto_funding_rate
        spread = features.average_bid_ask_spread_pct
        if strategy_profile_trend:
            advisory_notes.extend(
                self._trend_only_context_notes(
                    funding_rate=funding_rate,
                    spread=spread,
                )
            )
        else:
            if funding_rate is None:
                rejected_reasons.append("Crypto funding risk could not be evaluated.")
            elif abs(funding_rate) > self.max_abs_funding_rate:
                rejected_reasons.append("Crypto funding rate exceeds the paper risk limit.")
            if spread is None:
                rejected_reasons.append("Crypto spread risk could not be evaluated.")
            elif spread > self.max_spread_pct:
                rejected_reasons.append("Crypto bid-ask spread exceeds the paper risk limit.")
        if not recommendation.legs:
            rejected_reasons.append("No executable crypto paper leg was generated.")

        if rejected_reasons:
            return replace(
                recommendation,
                approved=False,
                position_size=0.0,
                reasons=[*recommendation.reasons, *advisory_notes],
                rejected_reasons=_deduplicate(rejected_reasons),
            )
        return replace(
            recommendation,
            approved=True,
            position_size=self.paper_position_size,
            reasons=[*recommendation.reasons, *advisory_notes],
        )

    def _trend_only_context_notes(
        self,
        *,
        funding_rate: float | None,
        spread: float | None,
    ) -> list[str]:
        notes = [
            "Strategy Profile trend-only crypto entry: funding and spread are treated as Flow/Depth context, not risk-gate blockers."
        ]
        if funding_rate is None:
            notes.append("Crypto funding rate unavailable; not blocking trend-only paper entry.")
        elif abs(funding_rate) > self.max_abs_funding_rate:
            notes.append(
                "Crypto funding rate exceeds the old paper risk limit; not blocking trend-only paper entry."
            )
        if spread is None:
            notes.append("Crypto bid/ask spread unavailable; not blocking trend-only paper entry.")
        elif spread > self.max_spread_pct:
            notes.append(
                "Crypto bid/ask spread exceeds the old paper risk limit; not blocking trend-only paper entry."
            )
        return notes


def _deduplicate(values: list[str]) -> list[str]:
    return list(dict.fromkeys(values))
