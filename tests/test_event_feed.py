from datetime import datetime

import pytest

from trading_ai.agents.advisory import IntermarketAgent, SentimentAgent
from trading_ai.data_engine.event_feed import (
    EventContextBuilder,
    JsonlEventFeedStore,
    MacroEvent,
    SentimentItem,
)
from trading_ai.data_engine.feature_engine import FeatureEngine
from trading_ai.models import MarketContext, MarketSnapshot


def test_event_feed_store_and_context_builder_normalize_preprocessed_inputs(tmp_path):
    now = datetime(2026, 6, 8, 10)
    store = JsonlEventFeedStore(str(tmp_path / "events.jsonl"))
    store.append_macro(MacroEvent("US CPI", now, "BANKNIFTY", -0.4, 3.1, 2.9))
    store.append_sentiment(SentimentItem("RBI keeps rates unchanged", now, "BANKNIFTY", 0.6))
    macro, sentiment = store.read_all()

    summary = EventContextBuilder().summarize(
        macro_events=macro,
        sentiment_items=sentiment,
        symbol="BANKNIFTY",
    )

    assert macro[0].surprise == pytest.approx(0.2)
    assert summary is not None
    assert summary.item_count == 2
    assert summary.average_macro_sentiment == -0.4
    assert summary.average_news_sentiment == 0.6


def test_macro_and_sentiment_agents_consume_event_context_advisory_only():
    now = datetime(2026, 6, 8, 10)
    context_summary = EventContextBuilder().summarize(
        macro_events=[MacroEvent("RBI Policy", now, "BANKNIFTY", 0.5)],
        sentiment_items=[SentimentItem("Banking stocks rally", now, "BANKNIFTY", 0.4)],
        symbol="BANKNIFTY",
    )
    context = MarketContext(
        snapshot=MarketSnapshot(
            symbol="BANKNIFTY",
            timestamp=now,
            last_price=54000,
            open=53900,
            high=54100,
            low=53800,
            close=54000,
            volume=1000,
            vwap=53950,
        ),
        event_context=context_summary,
    )
    features = FeatureEngine().build(context)

    assert IntermarketAgent().analyze(context, features).opinion == "macro_tailwind"
    assert SentimentAgent().analyze(context, features).opinion == "positive_news_sentiment"
