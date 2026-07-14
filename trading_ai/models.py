from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from enum import Enum
import json
from typing import Any


class Bias(str, Enum):
    BULLISH = "bullish"
    BEARISH = "bearish"
    NEUTRAL = "neutral"
    NO_TRADE = "no_trade"


class Strategy(str, Enum):
    MA_TREND_PULLBACK = "ma_trend_pullback"
    FUTURES_MOMENTUM = "futures_momentum"
    CRYPTO_PERPETUAL_MOMENTUM = "crypto_perpetual_momentum"
    BULL_PUT_SPREAD = "bull_put_spread"
    BEAR_CALL_SPREAD = "bear_call_spread"
    SHORT_STRANGLE = "short_strangle"
    OPTION_SELLING = "option_selling"
    WATCHLIST = "watchlist"
    NO_TRADE = "no_trade"


class RiskLevel(str, Enum):
    LOW = "low"
    LOW_MODERATE = "low_moderate"
    MODERATE = "moderate"
    HIGH = "high"


class PositionStatus(str, Enum):
    OPEN = "open"
    CLOSED = "closed"


@dataclass(frozen=True)
class MarketSnapshot:
    symbol: str
    timestamp: datetime
    last_price: float
    open: float
    high: float
    low: float
    close: float
    volume: int
    vwap: float
    oi: int = 0
    iv: float = 0.0
    india_vix: float = 0.0
    regime_hint: str = "unknown"
    mark_price: float | None = None
    spot_price: float | None = None
    funding_rate: float | None = None
    best_bid: float | None = None
    best_ask: float | None = None
    bid_quantity: int = 0
    ask_quantity: int = 0
    turnover: float | None = None
    peer_correlation: float | None = None
    crypto_mark_history_count: int = 0
    crypto_bounded_return_pct: float | None = None
    crypto_bounded_volatility_pct: float | None = None
    crypto_candle_history_count: int = 0
    crypto_candle_return_pct: float | None = None
    crypto_candle_volatility_pct: float | None = None
    crypto_top15_depth_available: bool = False
    crypto_top15_depth_imbalance: float | None = None
    crypto_top15_bid_quantity: float = 0.0
    crypto_top15_ask_quantity: float = 0.0
    crypto_trade_flow_available: bool = False
    crypto_aggressive_buy_volume: float = 0.0
    crypto_aggressive_sell_volume: float = 0.0
    crypto_trade_flow_imbalance: float | None = None
    crypto_trade_flow_window_seconds: int = 0
    crypto_funding_history_count: int = 0
    crypto_funding_percentile: float | None = None
    crypto_oi_history_count: int = 0
    crypto_oi_percentile: float | None = None
    crypto_exchange_status: str | None = None
    crypto_exchange_event: str | None = None
    crypto_long_account_ratio: float | None = None
    crypto_short_account_ratio: float | None = None
    crypto_long_liquidation_notional: float | None = None
    crypto_short_liquidation_notional: float | None = None
    crypto_liquidation_window_seconds: int = 0
    volume_source: str = "underlying"


@dataclass(frozen=True)
class OptionChainSnapshot:
    underlying: str
    expiry: str
    spot_price: float
    pcr: float
    max_pain: float
    call_oi: dict[float, int] = field(default_factory=dict)
    put_oi: dict[float, int] = field(default_factory=dict)
    call_iv: dict[float, float] = field(default_factory=dict)
    put_iv: dict[float, float] = field(default_factory=dict)
    call_volume: dict[float, int] = field(default_factory=dict)
    put_volume: dict[float, int] = field(default_factory=dict)
    call_ltp: dict[float, float] = field(default_factory=dict)
    put_ltp: dict[float, float] = field(default_factory=dict)
    call_best_bid: dict[float, float] = field(default_factory=dict)
    put_best_bid: dict[float, float] = field(default_factory=dict)
    call_best_ask: dict[float, float] = field(default_factory=dict)
    put_best_ask: dict[float, float] = field(default_factory=dict)
    call_bid_quantity: dict[float, int] = field(default_factory=dict)
    put_bid_quantity: dict[float, int] = field(default_factory=dict)
    call_ask_quantity: dict[float, int] = field(default_factory=dict)
    put_ask_quantity: dict[float, int] = field(default_factory=dict)
    future_ltp: float | None = None
    future_volume: int = 0
    future_oi: int = 0


@dataclass(frozen=True)
class MarketContext:
    snapshot: MarketSnapshot
    option_chain: OptionChainSnapshot | None = None
    breadth: Any | None = None
    event_context: Any | None = None


@dataclass(frozen=True)
class OptionGreeks:
    delta: float
    gamma: float
    theta: float
    vega: float


@dataclass(frozen=True)
class AtmOptionGreeks:
    strike: float
    call: OptionGreeks | None = None
    put: OptionGreeks | None = None


@dataclass(frozen=True)
class TimeframeTechnicalFeatures:
    history_count: int = 0
    ema_fast: float | None = None
    ema_slow: float | None = None
    previous_ema_fast: float | None = None
    previous_ema_slow: float | None = None
    rsi: float | None = None
    macd: float | None = None
    macd_signal: float | None = None
    atr: float | None = None
    supertrend_direction: str = "unknown"
    price_vs_vwap_pct: float | None = None


@dataclass(frozen=True)
class TimeframeMarketFeatures:
    history_count: int = 0
    price: float | None = None
    high: float | None = None
    low: float | None = None
    close: float | None = None
    realized_volatility_pct: float | None = None
    atr: float | None = None
    candle_volatility_pct: float | None = None
    aggressive_buy_volume: float = 0.0
    aggressive_sell_volume: float = 0.0
    trade_flow_imbalance: float | None = None
    oi_current: int | None = None
    oi_previous: int | None = None
    oi_change: int | None = None
    bid_depth: float = 0.0
    ask_depth: float = 0.0
    depth_imbalance: float | None = None


@dataclass(frozen=True)
class FeatureSet:
    symbol: str
    price_vs_vwap_pct: float
    intraday_range_pct: float
    momentum_pct: float
    pcr: float
    iv: float
    india_vix: float
    regime_hint: str
    technical_5m: TimeframeTechnicalFeatures = field(
        default_factory=TimeframeTechnicalFeatures
    )
    technical_15m: TimeframeTechnicalFeatures = field(
        default_factory=TimeframeTechnicalFeatures
    )
    timeframe_market: dict[str, TimeframeMarketFeatures] = field(default_factory=dict)
    technical_history_count: int = 0
    previous_close: float | None = None
    ema_9: float | None = None
    ema_21: float | None = None
    ema_44: float | None = None
    ema_fast: float | None = None
    ema_slow: float | None = None
    previous_ema_fast: float | None = None
    previous_ema_slow: float | None = None
    rsi: float | None = None
    previous_rsi: float | None = None
    macd: float | None = None
    macd_signal: float | None = None
    previous_macd: float | None = None
    previous_macd_signal: float | None = None
    atr: float | None = None
    cpr_pivot: float | None = None
    cpr_bottom_central: float | None = None
    cpr_top_central: float | None = None
    supertrend: float | None = None
    supertrend_direction: str = "unknown"
    price_history_count: int = 0
    prior_range_high: float | None = None
    prior_range_low: float | None = None
    range_breakout: str = "history_warmup"
    confirmed_fractal: str = "none"
    option_iv_available: bool = False
    average_call_iv: float | None = None
    average_put_iv: float | None = None
    atm_call_iv: float | None = None
    atm_put_iv: float | None = None
    put_call_iv_skew: float | None = None
    gamma_exposure_proxy_available: bool = False
    call_gamma_oi_proxy: float | None = None
    put_gamma_oi_proxy: float | None = None
    net_gamma_oi_proxy: float | None = None
    volatility_history_count: int = 0
    realized_volatility_pct: float | None = None
    iv_history_count: int = 0
    iv_percentile: float | None = None
    option_expiry: str | None = None
    calendar_days_to_expiry: int | None = None
    trading_days_to_expiry: int | None = None
    exchange_holiday_calendar_configured: bool = False
    expiry_phase: str = "unknown"
    atm_option_greeks: AtmOptionGreeks | None = None
    option_flow_baseline_available: bool = False
    call_oi_change: int | None = None
    put_oi_change: int | None = None
    call_volume_change: int | None = None
    put_volume_change: int | None = None
    market_depth_available: bool = False
    average_bid_ask_spread_pct: float | None = None
    order_book_imbalance: float | None = None
    total_bid_depth_quantity: int = 0
    total_ask_depth_quantity: int = 0
    liquidity_map_available: bool = False
    strongest_bid_liquidity_strike: float | None = None
    strongest_bid_liquidity_quantity: int = 0
    strongest_ask_liquidity_strike: float | None = None
    strongest_ask_liquidity_quantity: int = 0
    market_breadth_available: bool = False
    expected_breadth_constituent_count: int = 0
    breadth_constituent_count: int = 0
    breadth_coverage_pct: float | None = None
    advancing_constituents: int = 0
    declining_constituents: int = 0
    advance_decline_ratio: float | None = None
    pct_constituents_above_vwap: float | None = None
    pct_constituents_above_open: float | None = None
    pct_constituents_above_ema20: float | None = None
    weighted_breadth_score: float | None = None
    weighted_index_contribution_pct: float | None = None
    leading_sector: str | None = None
    lagging_sector: str | None = None
    event_context_available: bool = False
    event_context_item_count: int = 0
    average_macro_sentiment: float | None = None
    average_news_sentiment: float | None = None
    strongest_macro_event: str | None = None
    strongest_news_headline: str | None = None
    crypto_context_available: bool = False
    crypto_baseline_available: bool = False
    crypto_basis_pct: float | None = None
    crypto_funding_rate: float | None = None
    crypto_oi: int | None = None
    crypto_oi_change: int | None = None
    crypto_turnover: float | None = None
    crypto_turnover_change: float | None = None
    crypto_basis_change_pct: float | None = None
    crypto_funding_rate_change: float | None = None
    crypto_depth_imbalance_change: float | None = None
    crypto_session_return_pct: float | None = None
    crypto_btc_eth_correlation: float | None = None
    crypto_mark_history_count: int = 0
    crypto_bounded_return_pct: float | None = None
    crypto_bounded_volatility_pct: float | None = None
    crypto_candle_history_count: int = 0
    crypto_candle_return_pct: float | None = None
    crypto_candle_volatility_pct: float | None = None
    crypto_top15_depth_available: bool = False
    crypto_top15_depth_imbalance: float | None = None
    crypto_top15_bid_quantity: float = 0.0
    crypto_top15_ask_quantity: float = 0.0
    crypto_trade_flow_available: bool = False
    crypto_aggressive_buy_volume: float = 0.0
    crypto_aggressive_sell_volume: float = 0.0
    crypto_trade_flow_imbalance: float | None = None
    crypto_trade_flow_window_seconds: int = 0
    crypto_funding_history_count: int = 0
    crypto_funding_percentile: float | None = None
    crypto_oi_history_count: int = 0
    crypto_oi_percentile: float | None = None
    crypto_exchange_status: str | None = None
    crypto_exchange_event: str | None = None
    crypto_long_account_ratio: float | None = None
    crypto_short_account_ratio: float | None = None
    crypto_long_liquidation_notional: float | None = None
    crypto_short_liquidation_notional: float | None = None
    crypto_liquidation_window_seconds: int = 0
    historical_eod_available: bool = False
    historical_eod_date: str | None = None
    historical_eod_history_count: int = 0
    historical_eod_return_5d_pct: float | None = None
    historical_eod_pcr: float | None = None
    historical_eod_call_oi: int = 0
    historical_eod_put_oi: int = 0
    historical_eod_oi_balance_change: int | None = None
    historical_eod_regime: str = "unavailable"


@dataclass(frozen=True)
class AgentSignal:
    agent_name: str
    symbol: str
    bias: Bias
    confidence: float
    strength: float
    reasons: list[str] = field(default_factory=list)
    risk_flags: list[str] = field(default_factory=list)
    suggested_strategy: Strategy = Strategy.WATCHLIST


@dataclass(frozen=True)
class ConsensusDecision:
    symbol: str
    final_bias: Bias
    strategy: Strategy
    agreement_score: float
    conflict_score: float
    confidence_before_risk: float
    reasons: list[str] = field(default_factory=list)
    rejected_reasons: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class TradeLeg:
    symbol: str
    side: str
    quantity: int
    entry_price: float | None = None


@dataclass(frozen=True)
class TradeRecommendation:
    symbol: str
    strategy: Strategy
    direction: Bias
    legs: list[TradeLeg]
    confidence: float
    risk_level: RiskLevel
    position_size: float
    reasons: list[str]
    agent_consensus: dict[str, str]
    execution_mode: str = "PAPER"
    approved: bool = False
    rejected_reasons: list[str] = field(default_factory=list)
    position_action: str = "OPEN"
    entry_technical_history_count: int = 0
    entry_execution_plan: dict | None = None


@dataclass(frozen=True)
class AdvisorySignal:
    agent_name: str
    category: str
    opinion: str
    confidence: float
    data_status: str
    influenced_decision: bool
    reasons: list[str] = field(default_factory=list)
    missing_data: list[str] = field(default_factory=list)
    role: str = "directional"
    evidence_family: str = "unclassified"
    horizon: str = "intraday"
    direction: str = "neutral"
    strength: float = 0.0
    data_quality: float = 0.0
    freshness: str = "unknown"
    required_inputs: list[str] = field(default_factory=list)
    evidence_ids: list[str] = field(default_factory=list)



@dataclass(frozen=True)
class PaperExecutionResult:
    status: str
    recommendation: TradeRecommendation
    message: str
    journal_id: str | None = None
    position_id: str | None = None
    advisory_signals: list[AdvisorySignal] = field(default_factory=list)
    decision_evidence: dict[str, Any] = field(default_factory=dict)

    def to_json(self) -> str:
        def default(value: Any) -> Any:
            if isinstance(value, Enum):
                return value.value
            if isinstance(value, datetime):
                return value.isoformat()
            return str(value)

        return json.dumps(asdict(self), default=default, indent=2)


@dataclass(frozen=True)
class TradeJournalEntry:
    journal_id: str
    timestamp: datetime
    status: str
    symbol: str
    strategy: Strategy
    direction: Bias
    confidence: float
    risk_level: RiskLevel
    position_size: float
    approved: bool
    legs: list[TradeLeg]
    reasons: list[str]
    rejected_reasons: list[str]
    agent_consensus: dict[str, str]
    execution_mode: str
    message: str
    decision_evidence: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        def convert(value: Any) -> Any:
            if isinstance(value, Enum):
                return value.value
            if isinstance(value, datetime):
                return value.isoformat()
            if isinstance(value, list):
                return [convert(item) for item in value]
            if isinstance(value, dict):
                return {key: convert(item) for key, item in value.items()}
            return value

        return convert(asdict(self))


@dataclass(frozen=True)
class PaperPosition:
    position_id: str
    opened_at: datetime
    symbol: str
    strategy: Strategy
    direction: Bias
    legs: list[TradeLeg]
    entry_confidence: float
    risk_level: RiskLevel
    position_size: float
    entry_prices: dict[str, float] = field(default_factory=dict)
    status: PositionStatus = PositionStatus.OPEN
    opened_from_journal_id: str | None = None
    entry_count: int = 1
    average_entry_journal_ids: list[str] = field(default_factory=list)
    entry_technical_history_count: int = 0
    peak_unrealized_pnl: float = 0.0
    closed_at: datetime | None = None
    exit_reason: str | None = None
    realized_pnl: float | None = None

    def to_dict(self) -> dict[str, Any]:
        def convert(value: Any) -> Any:
            if isinstance(value, Enum):
                return value.value
            if isinstance(value, datetime):
                return value.isoformat()
            if isinstance(value, list):
                return [convert(item) for item in value]
            if isinstance(value, dict):
                return {key: convert(item) for key, item in value.items()}
            return value

        return convert(asdict(self))

