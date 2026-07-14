from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from enum import Enum
import json
from typing import Any

from trading_ai.agents.advisory import AdvisoryEngine, CryptoAdvisoryEngine
from trading_ai.config import AppConfig, ExecutionBrokerName, MarketDataProviderName, default_config
from trading_ai.contract_selection import ZerodhaContractSelector
from trading_ai.crypto_candle_capture import JsonlCryptoCandleStore
from trading_ai.crypto_strategy import CryptoPaperStrategy, CryptoRiskGate
from trading_ai.data_engine.feature_engine import FeatureEngine
from trading_ai.data_engine.breadth import JsonlMarketBreadthStore
from trading_ai.data_engine.indian_market_data import (
    IndianExchangeSessionPolicy,
    IndianMarketDataEngine,
    JsonlAdvisoryObservationStore,
    JsonlDepthSnapshotStore,
    JsonlNormalizedTickStore,
    JsonlOhlcCandleStore,
    JsonlOptionChainStore,
)
from trading_ai.data_engine.providers import build_market_data_provider
from trading_ai.decision_evidence import build_decision_evidence
from trading_ai.execution_engine.entry_execution import attach_entry_execution_plan
from trading_ai.execution_engine.entry_pricing import PaperEntryPricer
from trading_ai.execution_engine.journal import TradeJournal
from trading_ai.execution_engine.paper import PaperExecutionEngine
from trading_ai.execution_engine.position_risk import PositionRiskConfig, PositionRiskGate
from trading_ai.execution_engine.positions import PaperPositionStore
from trading_ai.execution_engine.shoonya import IntendedOrderStore, ShoonyaExecutionAdapter
from trading_ai.historical_eod_context import HistoricalEodContextStore
from trading_ai.ma_trend_strategy import MaTrendPullbackStrategy
from trading_ai.models import (
    AdvisorySignal,
    Bias,
    MarketContext,
    PaperExecutionResult,
    RiskLevel,
    Strategy,
    TradeLeg,
    TradeRecommendation,
)
from trading_ai.risk_engine.gate import RiskGate
from trading_ai.strategy_profile import (
    StrategyProfile,
    StrategyProfileStore,
    apply_strategy_profile_gate,
    evaluate_strategy_profile,
    profile_from_dict,
)
from trading_ai.strategy_builder import (
    StrategyDefinitionStore,
    apply_builder_preview_to_recommendation,
    preview_strategy_from_features,
    preview_strategy_from_candles,
)


@dataclass(frozen=True)
class WatchlistRunResult:
    results: list[PaperExecutionResult]
    errors: dict[str, str]

    def to_json(self) -> str:
        def default(value: Any) -> Any:
            if isinstance(value, Enum):
                return value.value
            return str(value)

        return json.dumps(asdict(self), default=default, indent=2)


class PaperDecisionPipeline:
    def __init__(
        self,
        config: AppConfig | None = None,
        session_stop_reason: str | None = None,
        position_risk_config: PositionRiskConfig | None = None,
        strategy_mode: str = "unified",
        equity_entry_notional: float | None = None,
        banknifty_option_lot_size: int = 30,
    ) -> None:
        self.config = config or default_config()
        self.session_stop_reason = session_stop_reason
        self.strategy_mode = strategy_mode
        self._equity_entry_notional_override = equity_entry_notional is not None
        self.strategy_profile_store = StrategyProfileStore()
        self.strategy_builder_store = StrategyDefinitionStore()
        self.strategy_profile = self._load_strategy_profile()
        self.strategy_definition: dict[str, Any] | None = None
        self._strategy_builder_candles = []
        self._last_strategy_builder_preview_by_symbol: dict[str, dict[str, Any]] = {}
        self.equity_entry_notional = (
            equity_entry_notional
            if equity_entry_notional is not None
            else self.strategy_profile.risk_limits.max_position_value
        )
        self.banknifty_option_lot_size = banknifty_option_lot_size
        provider = build_market_data_provider(self.config.market_data)
        self.market_data_provider = (
            provider
            if self.config.market_data.provider == MarketDataProviderName.DELTA
            else IndianMarketDataEngine(
                provider,
                tick_history_limit=self.config.market_data.indian_tick_history_limit,
                candle_interval_seconds=self.config.market_data.indian_candle_interval_seconds,
                stale_feed_max_age_seconds=self.config.market_data.indian_stale_feed_max_age_seconds,
                session_aware_stale_guard=self.config.market_data.indian_session_aware_stale_guard,
                holiday_file=self.config.market_data.indian_holiday_file,
                tick_store=(
                    JsonlNormalizedTickStore(self.config.market_data.indian_replay_store_file)
                    if self.config.market_data.indian_replay_store_file
                    else None
                ),
                candle_store=(
                    JsonlOhlcCandleStore(self.config.market_data.indian_candle_store_file)
                    if self.config.market_data.indian_candle_store_file
                    else None
                ),
                option_chain_store=(
                    JsonlOptionChainStore(self.config.market_data.indian_option_chain_store_file)
                    if self.config.market_data.indian_option_chain_store_file
                    else None
                ),
                depth_store=(
                    JsonlDepthSnapshotStore(self.config.market_data.indian_depth_store_file)
                    if self.config.market_data.indian_depth_store_file
                    else None
                ),
            )
        )
        journal = (
            TradeJournal(self.config.journal.file_path)
            if self.config.journal.enabled
            else None
        )
        self.position_store = (
            PaperPositionStore(self.config.positions.file_path)
            if self.config.positions.enabled
            else None
        )
        self.paper_execution = PaperExecutionEngine(
            journal=journal,
            position_store=self.position_store,
            entry_pricer=PaperEntryPricer(self.market_data_provider),
            broker_execution=self._build_broker_execution(),
            intended_order_store=self._build_intended_order_store(),
        )
        self.position_risk_gate = (
            PositionRiskGate(position_risk_config)
            if position_risk_config is not None
            else None
        )
        holiday_policy = (
            IndianExchangeSessionPolicy.from_json_file(self.config.market_data.indian_holiday_file)
            if (
                self.config.market_data.provider != MarketDataProviderName.DELTA
                and self.config.market_data.indian_holiday_file
            )
            else None
        )
        self.feature_engine = FeatureEngine(
            exchange_closed_dates=holiday_policy.closed_dates if holiday_policy else frozenset(),
            exchange_holiday_calendar_configured=holiday_policy is not None,
        )
        self.historical_eod_context = HistoricalEodContextStore(
            self.config.market_data.indian_historical_eod_context_file
            if self.config.market_data.provider != MarketDataProviderName.DELTA
            else None
        )
        self.breadth_store = (
            JsonlMarketBreadthStore(
                self.config.market_data.indian_breadth_history_file
            )
            if (
                self.config.market_data.provider != MarketDataProviderName.DELTA
                and self.config.market_data.indian_breadth_history_file
            )
            else None
        )
        if (
            self.config.market_data.provider != MarketDataProviderName.DELTA
            and self.config.market_data.indian_candle_feature_history_file
        ):
            self.feature_engine.prime(
                [
                    candle.to_snapshot()
                    for candle in JsonlOhlcCandleStore(
                        self.config.market_data.indian_candle_feature_history_file
                    ).read_all()
                ]
            )
        if (
            self.config.market_data.provider != MarketDataProviderName.DELTA
            and self.config.market_data.indian_feature_history_file
        ):
            self.feature_engine.prime(
                [
                    tick.to_snapshot()
                    for tick in JsonlNormalizedTickStore(
                        self.config.market_data.indian_feature_history_file
                    ).read_all()
                ]
            )
        if (
            self.config.market_data.provider == MarketDataProviderName.DELTA
            and self.config.market_data.delta_candle_store_file
        ):
            self._strategy_builder_candles = JsonlCryptoCandleStore(
                self.config.market_data.delta_candle_store_file
            ).read_all()
            self.feature_engine.prime(
                [
                    candle.to_snapshot()
                    for candle in self._strategy_builder_candles
                ]
            )
        self.advisory_engine = (
            CryptoAdvisoryEngine()
            if self.config.market_data.provider == MarketDataProviderName.DELTA
            else AdvisoryEngine()
        )
        self._last_features_by_symbol: dict[str, FeatureSet] = {}
        self._last_strategy_profile_score_by_symbol: dict[str, dict[str, object]] = {}
        if (
            self.config.market_data.provider != MarketDataProviderName.DELTA
            and self.config.market_data.indian_advisory_history_file
        ):
            self.advisory_engine.prime(
                JsonlAdvisoryObservationStore(
                    self.config.market_data.indian_advisory_history_file
                ).read_all()
            )
        self.risk_gate = RiskGate(
            min_trade_confidence=self.strategy_profile.min_trend_score,
        )
        self.contract_selector = ZerodhaContractSelector.from_market_data_config(
            self.config.market_data
        )
        self.crypto_strategy = CryptoPaperStrategy()
        self.crypto_risk_gate = CryptoRiskGate()
        self.ma_trend_strategy = MaTrendPullbackStrategy()

    def _build_broker_execution(self) -> ShoonyaExecutionAdapter | None:
        if (
            self.config.market_data.provider == MarketDataProviderName.DELTA
            or self.config.execution.broker != ExecutionBrokerName.SHOONYA
        ):
            return None
        return ShoonyaExecutionAdapter(self.config.execution)

    def _build_intended_order_store(self) -> IntendedOrderStore | None:
        if (
            self.config.market_data.provider == MarketDataProviderName.DELTA
            or self.config.execution.broker != ExecutionBrokerName.SHOONYA
        ):
            return None
        return IntendedOrderStore(self.config.execution.intended_orders_file)

    def run_symbol(self, symbol: str) -> PaperExecutionResult:
        self.strategy_profile = self._load_strategy_profile()
        self.strategy_definition = None
        if self.config.market_data.provider == MarketDataProviderName.DELTA:
            profile_payload = self.strategy_profile_store.load()
            self.strategy_definition = self.strategy_builder_store.active("crypto", profile_payload)
            compatibility = asdict(self.strategy_profile)
            compatibility["risk_limits"] = self.strategy_definition.get("risk_policy") or compatibility["risk_limits"]
            compatibility["exit_strategy"] = self.strategy_definition.get("exit_action") or compatibility["exit_strategy"]
            compatibility["entry_execution"] = self.strategy_definition.get("entry_action") or compatibility["entry_execution"]
            self.strategy_profile = profile_from_dict(compatibility)
        if not self._equity_entry_notional_override:
            self.equity_entry_notional = self.strategy_profile.risk_limits.max_position_value
        self.risk_gate = RiskGate(
            min_trade_confidence=self.strategy_profile.min_trend_score,
        )
        assert_ready = getattr(self.market_data_provider, "assert_ready", None)
        if assert_ready:
            assert_ready(require_banknifty_chain=symbol == "BANKNIFTY")
        market_context = self.market_data_provider.get_latest_context(symbol)
        if self.breadth_store is not None:
            breadth = self.breadth_store.latest(symbol)
            if breadth is not None:
                market_context = replace(market_context, breadth=breadth)
        features = self.feature_engine.build(market_context)
        features = self.historical_eod_context.enrich(
            features,
            timestamp=market_context.snapshot.timestamp,
        )
        self._last_features_by_symbol[symbol] = features
        advisory_signals = self.advisory_engine.analyze(market_context, features)
        decision_evidence: dict[str, Any] = {}
        builder_preview: dict[str, Any] | None = None
        if self.strategy_mode == "unified":
            profile_score = evaluate_strategy_profile(
                self.strategy_profile,
                features,
                None,
            )
            self._last_strategy_profile_score_by_symbol[symbol] = profile_score.to_dict()
            if self.config.market_data.provider == MarketDataProviderName.DELTA:
                definition = self.strategy_definition or self.strategy_builder_store.active("crypto", self.strategy_profile_store.load())
                recommendation = _base_strategy_recommendation(symbol, crypto=True)
                if any(group.get("enabled", True) for group in definition.get("condition_groups") or []):
                    completed_live = self.feature_engine.candles.completed(symbol)
                    candle_rows = [row for row in self._strategy_builder_candles if row.symbol == symbol]
                    existing_starts = {item.interval_start for item in candle_rows}
                    candle_rows.extend(row for row in completed_live if row.interval_start not in existing_starts)
                    builder_preview = (
                        preview_strategy_from_candles(
                            definition,
                            candles=sorted(candle_rows, key=lambda row: row.interval_start),
                            features=features,
                        )
                        if candle_rows
                        else preview_strategy_from_features(
                            definition,
                            features=features,
                        )
                    )
                    self._last_strategy_builder_preview_by_symbol[symbol] = builder_preview
                    recommendation = apply_builder_preview_to_recommendation(
                        recommendation,
                        builder_preview,
                    )
                else:
                    recommendation = apply_strategy_profile_gate(recommendation, profile_score)
                approved = self.crypto_risk_gate.evaluate(recommendation, features)
            else:
                recommendation = _base_strategy_recommendation(symbol, crypto=False)
                recommendation = apply_strategy_profile_gate(recommendation, profile_score)
                approved = self.risk_gate.evaluate(
                    self.contract_selector.select(recommendation)
                )
            approved = attach_entry_execution_plan(
                approved,
                config=self.strategy_profile.entry_execution,
                context=market_context,
                features=features,
                profile_score=profile_score,
            )
        elif self.strategy_mode == "ma_trend_pullback":
            recommendation = self.ma_trend_strategy.recommend(
                features,
                market_context,
                crypto=self.config.market_data.provider == MarketDataProviderName.DELTA,
            )
            recommendation = self._apply_ma_market_sizing(
                recommendation,
                market_context,
            )
            approved = self.risk_gate.evaluate(recommendation)
        else:
            recommendation = self.crypto_strategy.recommend(features)
            approved = self.crypto_risk_gate.evaluate(recommendation, features)
        approved = replace(
            approved,
            entry_technical_history_count=_technical_history_count_for_timeframe(
                features,
                self.strategy_profile.exit_strategy.timeframe,
            ),
        )
        gated = self._apply_session_gate(approved)
        gated = self._apply_position_risk_gate(gated)
        journal_ready = self._attach_advisory_snapshot(gated, advisory_signals)
        if self.config.market_data.provider == MarketDataProviderName.DELTA and self.strategy_mode == "unified":
            definition = self.strategy_definition or self.strategy_builder_store.active(
                "crypto", self.strategy_profile_store.load()
            )
            decision_evidence = build_decision_evidence(
                context=market_context,
                strategy_definition=definition,
                profile_score=profile_score.to_dict(),
                builder_preview=builder_preview,
                recommendation=journal_ready,
            )
        return replace(
            self.paper_execution.execute(journal_ready, decision_evidence=decision_evidence),
            advisory_signals=advisory_signals,
        )

    def _apply_ma_market_sizing(
        self,
        recommendation: TradeRecommendation,
        context: MarketContext,
    ) -> TradeRecommendation:
        if not recommendation.legs:
            return recommendation
        if self.config.market_data.provider == MarketDataProviderName.DELTA:
            return replace(
                recommendation,
                legs=[replace(leg, quantity=1) for leg in recommendation.legs],
            )
        if recommendation.symbol == "BANKNIFTY":
            if (
                recommendation.position_action == "AVERAGE"
                and self.position_store is not None
            ):
                existing = next(
                    (
                        position
                        for position in self.position_store.open_positions()
                        if position.get("symbol") == "BANKNIFTY"
                        and position.get("direction") == recommendation.direction.value
                        and position.get("strategy") == Strategy.OPTION_SELLING.value
                    ),
                    None,
                )
                if existing is not None:
                    return _banknifty_average_option(
                        recommendation,
                        context,
                        existing,
                        lot_size=self.banknifty_option_lot_size,
                    )
            return _banknifty_short_option(
                recommendation,
                context,
                lot_size=self.banknifty_option_lot_size,
            )
        if self.equity_entry_notional is not None:
            price = float(context.snapshot.last_price)
            quantity = int(self.equity_entry_notional // price) if price > 0 else 0
            if quantity < 1:
                return replace(
                    recommendation,
                    legs=[],
                    rejected_reasons=[
                        *recommendation.rejected_reasons,
                        "Price exceeds the configured per-entry equity notional.",
                    ],
                )
            return replace(
                recommendation,
                legs=[replace(leg, quantity=quantity) for leg in recommendation.legs],
                reasons=[
                    *recommendation.reasons,
                    f"Entry notional capped at INR {self.equity_entry_notional:g}.",
                ],
            )
        return recommendation

    def run_watchlist(self, symbols: list[str]) -> WatchlistRunResult:
        results = []
        errors = {}
        for symbol in symbols:
            try:
                results.append(self.run_symbol(symbol))
            except Exception as exc:
                errors[symbol] = str(exc)
        return WatchlistRunResult(results=results, errors=errors)

    @staticmethod
    def _attach_advisory_snapshot(
        recommendation: TradeRecommendation,
        advisory_signals: list[AdvisorySignal],
    ) -> TradeRecommendation:
        return replace(
            recommendation,
            agent_consensus={
                **recommendation.agent_consensus,
                **{
                    signal.agent_name: signal.opinion
                    for signal in advisory_signals
                },
            },
        )

    @staticmethod
    def _build_advisory_paper_candidate(
        features,
        advisory_signals: list[AdvisorySignal],
        current: TradeRecommendation,
        market_context: MarketContext | None = None,
    ) -> TradeRecommendation | None:
        if current.approved or current.legs or features.crypto_context_available:
            return None

        by_agent = {signal.agent_name: signal for signal in advisory_signals}
        meta = by_agent.get("meta_strategy_advisory_agent")
        technical = by_agent.get("technical_trend_advisory_agent")
        regime = by_agent.get("market_regime_advisory_agent")
        confidence = by_agent.get("advisory_confidence_agent")
        risk = by_agent.get("advisory_risk_capital_agent")
        collaboration = by_agent.get("advisory_collaboration_bus")
        required = [meta, technical, regime, confidence, risk, collaboration]
        if any(signal is None for signal in required):
            return None
        if features.technical_history_count < 35:
            return None
        if collaboration.opinion in {
            "directional_contradiction",
            "no_directional_consensus",
        }:
            return None
        if risk.opinion == "risk_blocked":
            return None
        if confidence.confidence < 70:
            return None

        futures_direction = (
            Bias.BULLISH
            if meta.opinion in {"futures_bullish_momentum_watch", "index_bullish_breakout_watch"}
            else Bias.BEARISH
            if meta.opinion in {"futures_bearish_momentum_watch", "index_bearish_breakout_watch"}
            else None
        )
        if futures_direction is not None and confidence.confidence >= 75:
            direction_value = futures_direction.value
            if (
                technical.opinion == f"technical_trend_{direction_value}"
                and regime.opinion == f"{direction_value}_trend_regime"
            ):
                side = "BUY" if futures_direction == Bias.BULLISH else "SELL"
                return TradeRecommendation(
                    symbol=features.symbol,
                    strategy=Strategy.FUTURES_MOMENTUM,
                    direction=futures_direction,
                    legs=[
                        TradeLeg(
                            symbol=f"{features.symbol} FUT",
                            side=side,
                            quantity=1,
                        )
                    ],
                    confidence=round(confidence.confidence, 2),
                    risk_level=RiskLevel.LOW_MODERATE
                    if confidence.confidence >= 80
                    else RiskLevel.MODERATE,
                    position_size=0.0,
                    reasons=[
                        "Paper-only advisory bridge activated after strict advanced-agent alignment.",
                        f"Meta strategy={meta.opinion}; technical={technical.opinion}; regime={regime.opinion}.",
                        f"Advisory confidence={confidence.confidence:.2f}; advisory risk={risk.opinion}.",
                        "Live broker order placement remains disabled.",
                    ],
                    agent_consensus={
                        **current.agent_consensus,
                        **{
                            signal.agent_name: signal.opinion
                            for signal in advisory_signals
                        },
                    },
                    approved=False,
                )

        option_direction = (
            Bias.BULLISH
            if meta.opinion in {
                "futures_bullish_momentum_watch",
                "index_bullish_breakout_watch",
                "index_bullish_setup_watch",
            }
            else Bias.BEARISH
            if meta.opinion in {
                "futures_bearish_momentum_watch",
                "index_bearish_breakout_watch",
                "index_bearish_setup_watch",
            }
            else None
        )
        if option_direction is None or market_context is None:
            return None
        if technical.opinion == f"technical_trend_{_opposite(option_direction).value}":
            return None
        if regime.opinion == f"{_opposite(option_direction).value}_trend_regime":
            return None
        if (
            features.market_breadth_available
            and features.breadth_coverage_pct < 80
        ):
            return None

        spread = _defined_risk_credit_spread(
            features.symbol,
            option_direction,
            market_context,
        )
        if spread is None:
            return None
        strategy, legs, max_loss = spread
        return TradeRecommendation(
            symbol=features.symbol,
            strategy=strategy,
            direction=option_direction,
            legs=legs,
            confidence=round(confidence.confidence, 2),
            risk_level=RiskLevel.LOW_MODERATE,
            position_size=0.0,
            reasons=[
                "Paper-only defined-risk option bridge activated.",
                f"Meta strategy={meta.opinion}; technical={technical.opinion}; regime={regime.opinion}.",
                f"Estimated maximum loss per unit={max_loss:.2f}; both spread legs are mandatory.",
                "Live broker order placement remains disabled.",
            ],
            agent_consensus={
                **current.agent_consensus,
                **{
                    signal.agent_name: signal.opinion
                    for signal in advisory_signals
                },
            },
            approved=False,
        )

    def _apply_session_gate(
        self,
        recommendation: TradeRecommendation,
    ) -> TradeRecommendation:
        if not self.session_stop_reason or not recommendation.approved:
            return recommendation

        rejected_reasons = list(recommendation.rejected_reasons)
        rejected_reasons.append(
            f"Session stop-trading active: {self.session_stop_reason}"
        )
        return replace(
            recommendation,
            approved=False,
            rejected_reasons=rejected_reasons,
        )

    def _apply_position_risk_gate(
        self,
        recommendation: TradeRecommendation,
    ) -> TradeRecommendation:
        if self.position_risk_gate is None or self.position_store is None:
            return recommendation
        self._apply_strategy_profile_risk_limits()
        return self.position_risk_gate.evaluate(
            recommendation,
            self.position_store.open_positions(),
        )

    def _load_strategy_profile(self) -> StrategyProfile:
        return self.strategy_profile_store.active_profile(self._market_key())

    def _market_key(self) -> str:
        return (
            "crypto"
            if self.config.market_data.provider == MarketDataProviderName.DELTA
            else "nse"
        )

    def _apply_strategy_profile_risk_limits(self) -> None:
        if self.position_risk_gate is None:
            return
        limits = self.strategy_profile.risk_limits
        self.position_risk_gate = PositionRiskGate(
            PositionRiskConfig(
                stop_loss=limits.stop_loss,
                max_open_positions=limits.max_open_positions,
                max_positions_per_symbol=limits.max_positions_per_symbol,
                max_open_risk=limits.max_open_risk,
                max_average_reentries=limits.max_average_reentries,
            )
        )


def _opposite(direction: Bias) -> Bias:
    return Bias.BEARISH if direction == Bias.BULLISH else Bias.BULLISH


def _base_strategy_recommendation(symbol: str, *, crypto: bool) -> TradeRecommendation:
    return TradeRecommendation(
        symbol=symbol,
        strategy=Strategy.CRYPTO_PERPETUAL_MOMENTUM if crypto else Strategy.NO_TRADE,
        direction=Bias.NO_TRADE,
        legs=[],
        confidence=0.0,
        risk_level=RiskLevel.MODERATE,
        position_size=0.0,
        reasons=["Strategy Builder/Profile rules are the sole decision source."],
        agent_consensus={},
        execution_mode="PAPER_CRYPTO" if crypto else "PAPER",
        approved=False,
    )


def _banknifty_short_option(
    recommendation: TradeRecommendation,
    context: MarketContext,
    *,
    lot_size: int,
) -> TradeRecommendation:
    chain = context.option_chain
    if chain is None:
        return replace(
            recommendation,
            legs=[],
            rejected_reasons=[
                *recommendation.rejected_reasons,
                "BANKNIFTY option chain is unavailable.",
            ],
        )
    option_type = "PE" if recommendation.direction == Bias.BULLISH else "CE"
    ltps = chain.put_ltp if option_type == "PE" else chain.call_ltp
    bids = chain.put_best_bid if option_type == "PE" else chain.call_best_bid
    strikes = [
        strike
        for strike in set(ltps) | set(bids)
        if (
            strike < chain.spot_price
            if option_type == "PE"
            else strike > chain.spot_price
        )
        and float(bids.get(strike) or ltps.get(strike) or 0) > 0
    ]
    if not strikes:
        return replace(
            recommendation,
            legs=[],
            rejected_reasons=[
                *recommendation.rejected_reasons,
                f"No liquid OTM BANKNIFTY {option_type} contract is available.",
            ],
        )
    strike = max(strikes) if option_type == "PE" else min(strikes)
    premium = float(bids.get(strike) or ltps.get(strike) or 0)
    return replace(
        recommendation,
        strategy=Strategy.OPTION_SELLING,
        legs=[
            TradeLeg(
                symbol=f"BANKNIFTY {strike:g} {option_type}",
                side="SELL",
                quantity=lot_size,
                entry_price=premium,
            )
        ],
        reasons=[
            *recommendation.reasons,
            f"BANKNIFTY paper-only OTM {option_type} selling: one {lot_size}-share lot.",
        ],
    )


def _banknifty_average_option(
    recommendation: TradeRecommendation,
    context: MarketContext,
    position: dict,
    *,
    lot_size: int,
) -> TradeRecommendation:
    legs = position.get("legs") or []
    if len(legs) != 1:
        return replace(
            recommendation,
            legs=[],
            rejected_reasons=[
                *recommendation.rejected_reasons,
                "BANKNIFTY average re-entry requires one existing short-option leg.",
            ],
        )
    symbol = str(legs[0].get("symbol") or "")
    parts = symbol.split()
    if len(parts) < 3 or parts[-1] not in {"CE", "PE"}:
        return replace(
            recommendation,
            legs=[],
            rejected_reasons=[
                *recommendation.rejected_reasons,
                "Existing BANKNIFTY option contract could not be parsed.",
            ],
        )
    strike = float(parts[-2])
    option_type = parts[-1]
    chain = context.option_chain
    if chain is None:
        premium = 0.0
    elif option_type == "PE":
        premium = float(chain.put_best_bid.get(strike) or chain.put_ltp.get(strike) or 0)
    else:
        premium = float(chain.call_best_bid.get(strike) or chain.call_ltp.get(strike) or 0)
    if premium <= 0:
        return replace(
            recommendation,
            legs=[],
            rejected_reasons=[
                *recommendation.rejected_reasons,
                "Existing BANKNIFTY option has no valid re-entry premium.",
            ],
        )
    return replace(
        recommendation,
        strategy=Strategy.OPTION_SELLING,
        legs=[
            TradeLeg(
                symbol=symbol,
                side="SELL",
                quantity=lot_size,
                entry_price=premium,
            )
        ],
        reasons=[
            *recommendation.reasons,
            f"BANKNIFTY average re-entry adds one {lot_size}-share lot to {symbol}.",
        ],
    )


def _defined_risk_credit_spread(
    symbol: str,
    direction: Bias,
    market_context: MarketContext,
) -> tuple[Strategy, list[TradeLeg], float] | None:
    chain = market_context.option_chain
    if chain is None:
        return None

    if direction == Bias.BULLISH:
        option_type = "PE"
        strategy = Strategy.BULL_PUT_SPREAD
        oi = chain.put_oi
        ltps = chain.put_ltp
        sell_prices = chain.put_best_bid
        buy_prices = chain.put_best_ask
        eligible = sorted(
            strike
            for strike in set(oi) | set(ltps)
            if strike < chain.spot_price
        )
        pairs = [
            (sell_strike, max(strike for strike in eligible if strike < sell_strike))
            for sell_strike in eligible
            if any(strike < sell_strike for strike in eligible)
        ]
    else:
        option_type = "CE"
        strategy = Strategy.BEAR_CALL_SPREAD
        oi = chain.call_oi
        ltps = chain.call_ltp
        sell_prices = chain.call_best_bid
        buy_prices = chain.call_best_ask
        eligible = sorted(
            strike
            for strike in set(oi) | set(ltps)
            if strike > chain.spot_price
        )
        pairs = [
            (sell_strike, min(strike for strike in eligible if strike > sell_strike))
            for sell_strike in eligible
            if any(strike > sell_strike for strike in eligible)
        ]

    candidates = []
    for sell_strike, buy_strike in pairs:
        sell_price = float(sell_prices.get(sell_strike) or ltps.get(sell_strike) or 0)
        buy_price = float(buy_prices.get(buy_strike) or ltps.get(buy_strike) or 0)
        width = abs(buy_strike - sell_strike)
        credit = sell_price - buy_price
        max_loss = width - credit
        if sell_price <= 0 or buy_price <= 0 or credit <= 0 or max_loss <= 0:
            continue
        candidates.append(
            (
                int(oi.get(sell_strike) or 0),
                -abs(sell_strike - chain.spot_price),
                sell_strike,
                buy_strike,
                sell_price,
                buy_price,
                max_loss,
            )
        )

    if not candidates:
        return None
    _, _, sell_strike, buy_strike, sell_price, buy_price, max_loss = max(candidates)
    return (
        strategy,
        [
            TradeLeg(
                symbol=f"{symbol} {sell_strike:g} {option_type}",
                side="SELL",
                quantity=1,
                entry_price=sell_price,
            ),
            TradeLeg(
                symbol=f"{symbol} {buy_strike:g} {option_type}",
                side="BUY",
                quantity=1,
                entry_price=buy_price,
            ),
        ],
        max_loss,
    )


def parse_watchlist(value: str) -> list[str]:
    return [symbol.strip() for symbol in value.split(",") if symbol.strip()]


def _technical_history_count_for_timeframe(features, timeframe: str) -> int:
    if timeframe == "5m":
        return int(getattr(features.technical_5m, "history_count", 0))
    if timeframe == "15m":
        return int(getattr(features.technical_15m, "history_count", 0))
    return int(getattr(features, "technical_history_count", 0))

