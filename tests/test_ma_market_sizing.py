from datetime import datetime

from trading_ai.config import AppConfig, MarketDataConfig, MarketDataProviderName
from trading_ai.models import (
    Bias,
    MarketContext,
    MarketSnapshot,
    OptionChainSnapshot,
    RiskLevel,
    Strategy,
    TradeLeg,
    TradeRecommendation,
)
from trading_ai.watchlist import PaperDecisionPipeline, _banknifty_average_option


def _recommendation(symbol: str, direction: Bias, action: str = "OPEN"):
    return TradeRecommendation(
        symbol=symbol,
        strategy=Strategy.MA_TREND_PULLBACK,
        direction=direction,
        legs=[
            TradeLeg(
                symbol=symbol,
                side="BUY" if direction == Bias.BULLISH else "SELL",
                quantity=1,
            )
        ],
        confidence=80,
        risk_level=RiskLevel.MODERATE,
        position_size=0,
        reasons=[],
        agent_consensus={},
        position_action=action,
    )


def _context(symbol: str, price: float, chain=None):
    return MarketContext(
        snapshot=MarketSnapshot(
            symbol=symbol,
            timestamp=datetime(2026, 6, 10, 12),
            last_price=price,
            open=price,
            high=price,
            low=price,
            close=price,
            volume=1,
            vwap=price,
        ),
        option_chain=chain,
    )


def _pipeline(*, notional=None):
    return PaperDecisionPipeline(
        AppConfig(
            market_data=MarketDataConfig(
                provider=MarketDataProviderName.KOTAK,
                api_key="unit-test-kotak-key",
                instrument_map={},
            )
        ),
        strategy_mode="ma_trend_pullback",
        equity_entry_notional=notional,
    )


def test_nifty_equity_entry_is_capped_at_ten_thousand_rupees():
    sized = _pipeline(notional=10000)._apply_ma_market_sizing(
        _recommendation("TCS", Bias.BULLISH),
        _context("TCS", 625),
    )

    assert sized.legs[0].quantity == 16
    assert sized.legs[0].quantity * 625 <= 10000


def test_banknifty_bullish_signal_sells_one_otm_put_lot():
    chain = OptionChainSnapshot(
        underlying="BANKNIFTY",
        expiry="2026-06-30",
        spot_price=55050,
        pcr=1,
        max_pain=55000,
        put_ltp={54900: 100, 55000: 130},
        put_best_bid={54900: 99, 55000: 129},
    )

    sized = _pipeline()._apply_ma_market_sizing(
        _recommendation("BANKNIFTY", Bias.BULLISH),
        _context("BANKNIFTY", 55050, chain),
    )

    assert sized.strategy == Strategy.OPTION_SELLING
    assert sized.legs == [
        TradeLeg("BANKNIFTY 55000 PE", "SELL", 30, 129)
    ]


def test_banknifty_bearish_signal_sells_one_otm_call_lot():
    chain = OptionChainSnapshot(
        underlying="BANKNIFTY",
        expiry="2026-06-30",
        spot_price=55050,
        pcr=1,
        max_pain=55000,
        call_ltp={55100: 125, 55200: 95},
        call_best_bid={55100: 124, 55200: 94},
    )

    sized = _pipeline()._apply_ma_market_sizing(
        _recommendation("BANKNIFTY", Bias.BEARISH),
        _context("BANKNIFTY", 55050, chain),
    )

    assert sized.legs == [
        TradeLeg("BANKNIFTY 55100 CE", "SELL", 30, 124)
    ]


def test_banknifty_reentry_adds_same_contract_for_weighted_average():
    chain = OptionChainSnapshot(
        underlying="BANKNIFTY",
        expiry="2026-06-30",
        spot_price=55200,
        pcr=1,
        max_pain=55000,
        put_ltp={55000: 90},
        put_best_bid={55000: 89},
    )

    sized = _banknifty_average_option(
        _recommendation("BANKNIFTY", Bias.BULLISH, "AVERAGE"),
        _context("BANKNIFTY", 55200, chain),
        {
            "legs": [
                {
                    "symbol": "BANKNIFTY 55000 PE",
                    "side": "SELL",
                    "quantity": 30,
                    "entry_price": 129,
                }
            ]
        },
        lot_size=30,
    )

    assert sized.strategy == Strategy.OPTION_SELLING
    assert sized.position_action == "AVERAGE"
    assert sized.legs == [
        TradeLeg("BANKNIFTY 55000 PE", "SELL", 30, 89)
    ]
