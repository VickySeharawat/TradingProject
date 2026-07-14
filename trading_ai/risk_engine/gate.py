from dataclasses import replace

from trading_ai.models import Strategy, TradeRecommendation


class RiskGate:
    def __init__(
        self,
        *,
        min_trade_confidence: float = 65.0,
        reduced_size_confidence: float = 75.0,
    ) -> None:
        self.min_trade_confidence = min_trade_confidence
        self.reduced_size_confidence = reduced_size_confidence

    def evaluate(self, recommendation: TradeRecommendation) -> TradeRecommendation:
        rejected_reasons = list(recommendation.rejected_reasons)

        if recommendation.strategy == Strategy.NO_TRADE:
            rejected_reasons.append("Consensus selected no trade.")

        if recommendation.confidence < self.min_trade_confidence:
            rejected_reasons.append("Confidence is below the minimum trading threshold.")

        if not recommendation.legs:
            rejected_reasons.append("No executable paper legs were generated.")

        if rejected_reasons:
            return replace(
                recommendation,
                approved=False,
                position_size=0.0,
                rejected_reasons=rejected_reasons,
            )

        position_size = 0.5 if recommendation.confidence < self.reduced_size_confidence else 1.0
        return replace(recommendation, approved=True, position_size=position_size)
