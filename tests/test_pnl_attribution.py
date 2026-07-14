from trading_ai.execution_engine.pnl_attribution import summarize_pnl_attribution
from trading_ai.models import AdvisorySignal, Bias, RiskLevel, Strategy, TradeRecommendation
from trading_ai.watchlist import PaperDecisionPipeline


def test_pnl_attribution_reconciles_strategy_and_tracks_agent_participation():
    journals = [
        {
            "journal_id": "paper-000001",
            "agent_consensus": {"trend_agent": "bullish", "risk_agent": "neutral"},
        },
        {
            "journal_id": "paper-000002",
            "agent_consensus": {"trend_agent": "bearish", "risk_agent": "neutral"},
        },
    ]
    positions = [
        {
            "status": "closed",
            "strategy": "futures_momentum",
            "realized_pnl": 120,
            "opened_from_journal_id": "paper-000001",
        },
        {
            "status": "closed",
            "strategy": "futures_momentum",
            "realized_pnl": -40,
            "opened_from_journal_id": "paper-000002",
        },
        {
            "status": "open",
            "strategy": "futures_momentum",
            "realized_pnl": None,
            "opened_from_journal_id": "paper-000003",
        },
    ]

    report = summarize_pnl_attribution(journals, positions)

    assert report["closed_trades"] == 2
    assert report["total_realized_pnl"] == 80.0
    assert report["by_strategy"]["futures_momentum"]["realized_pnl"] == 80.0
    assert report["by_strategy"]["futures_momentum"]["win_rate_pct"] == 50.0
    assert report["learning"]["expectancy"] == 40.0
    assert report["learning"]["profit_factor"] == 3.0
    assert report["learning"]["max_drawdown"] == 40.0
    assert report["learning"]["max_consecutive_losses"] == 1
    assert report["learning"]["recommendation"] == "insufficient_sample"
    assert report["by_agent"]["trend_agent"]["realized_pnl"] == 80.0
    assert report["by_agent"]["trend_agent"]["opinions"]["bullish"]["realized_pnl"] == 120.0
    assert report["by_agent"]["risk_agent"]["trades"] == 2
    assert report["session_memory"]["validated_count"] == 1
    assert report["session_memory"]["invalidated_count"] == 1
    assert report["session_memory"]["influenced_decision"] is False
    assert report["historical_patterns"][0]["strategy"] == "futures_momentum"
    assert report["historical_patterns"][0]["analog_readiness"] == "insufficient_history"


def test_pnl_attribution_reports_closed_position_without_matching_journal():
    report = summarize_pnl_attribution(
        [],
        [
            {
                "status": "closed",
                "strategy": "crypto_perpetual_momentum",
                "realized_pnl": 25,
                "opened_from_journal_id": "paper-missing",
            }
        ],
    )

    assert report["linked_trades"] == 0
    assert report["unlinked_trades"] == 1
    assert report["by_agent"] == {}
    assert report["by_strategy"]["crypto_perpetual_momentum"]["realized_pnl"] == 25.0


def test_advisory_snapshot_extends_consensus_without_changing_recommendation():
    recommendation = TradeRecommendation(
        symbol="BTCUSD",
        strategy=Strategy.CRYPTO_PERPETUAL_MOMENTUM,
        direction=Bias.BEARISH,
        legs=[],
        confidence=70,
        risk_level=RiskLevel.MODERATE,
        position_size=0.25,
        reasons=[],
        agent_consensus={"crypto_paper_strategy": "bearish"},
        approved=True,
    )
    enriched = PaperDecisionPipeline._attach_advisory_snapshot(
        recommendation,
        [
            AdvisorySignal(
                "crypto_basis_advisory_agent",
                "crypto_basis",
                "negative_basis",
                60,
                "partial",
                False,
            )
        ],
    )

    assert enriched.approved is True
    assert enriched.confidence == 70
    assert enriched.agent_consensus == {
        "crypto_paper_strategy": "bearish",
        "crypto_basis_advisory_agent": "negative_basis",
    }
    assert recommendation.agent_consensus == {"crypto_paper_strategy": "bearish"}


def test_learning_loop_gates_promotion_and_demotion_by_sample_size():
    winning = summarize_pnl_attribution(
        [],
        [
            {
                "status": "closed",
                "strategy": "momentum",
                "realized_pnl": 10 if index % 4 else -5,
                "closed_at": f"2026-06-{index + 1:02d}T10:00:00",
            }
            for index in range(20)
        ],
    )
    losing = summarize_pnl_attribution(
        [],
        [
            {
                "status": "closed",
                "strategy": "momentum",
                "realized_pnl": -10 if index % 4 else 5,
                "closed_at": f"2026-06-{index + 1:02d}T10:00:00",
            }
            for index in range(20)
        ],
    )

    assert winning["learning"]["recommendation"] == "promotion_candidate"
    assert winning["learning"]["influenced_decision"] is False
    assert losing["learning"]["recommendation"] == "demotion_candidate"
    assert losing["learning"]["influenced_decision"] is False


def test_session_memory_tracks_active_and_bounded_closed_assumptions():
    report = summarize_pnl_attribution(
        [
            {
                "journal_id": "paper-open",
                "agent_consensus": {"market_regime_advisory_agent": "bullish_trend_regime"},
            }
        ],
        [
            {
                "position_id": "position-open",
                "symbol": "BANKNIFTY",
                "status": "open",
                "strategy": "futures_momentum",
                "direction": "bullish",
                "opened_from_journal_id": "paper-open",
            },
            *[
                {
                    "position_id": f"position-{index}",
                    "symbol": "BANKNIFTY",
                    "status": "closed",
                    "strategy": "futures_momentum",
                    "direction": "bullish",
                    "realized_pnl": -1,
                    "closed_at": f"2026-06-{index + 1:02d}T10:00:00",
                }
                for index in range(21)
            ],
        ],
    )

    memory = report["session_memory"]
    assert memory["active_count"] == 1
    assert memory["active_assumptions"][0]["regime"] == "bullish_trend_regime"
    assert memory["invalidated_count"] == 21
    assert len(memory["invalidated_assumptions"]) == 20


def test_historical_pattern_requires_five_exact_matches():
    report = summarize_pnl_attribution(
        [
            {
                "journal_id": f"paper-{index}",
                "direction": "bearish",
                "agent_consensus": {
                    "crypto_session_regime_advisory_agent": "negative_session_regime"
                },
            }
            for index in range(5)
        ],
        [
            {
                "status": "closed",
                "strategy": "crypto_perpetual_momentum",
                "direction": "bearish",
                "realized_pnl": 10,
                "opened_from_journal_id": f"paper-{index}",
            }
            for index in range(5)
        ],
    )

    pattern = report["historical_patterns"][0]
    assert pattern["trades"] == 5
    assert pattern["regime"] == "negative_session_regime"
    assert pattern["analog_readiness"] == "usable_exact_match"
    assert pattern["influenced_decision"] is False
