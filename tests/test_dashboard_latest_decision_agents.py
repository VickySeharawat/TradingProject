import json

from trading_ai.reporting import build_react_dashboard_data


def test_dashboard_exposes_latest_decision_agent_consensus(tmp_path):
    journal_file = tmp_path / "journal.jsonl"
    journal_file.write_text(
        json.dumps(
            {
                "journal_id": "paper-000001",
                "timestamp": "2026-06-08T13:00:00",
                "status": "REJECTED",
                "symbol": "BANKNIFTY",
                "strategy": "futures_momentum",
                "approved": False,
                "agent_consensus": {
                    "technical_trend_advisory_agent": "technical_trend_bearish",
                    "meta_strategy_advisory_agent": "futures_bearish_momentum_watch",
                },
            }
        )
        + "\n",
        encoding="utf-8",
    )

    data = build_react_dashboard_data(
        journal_file=str(journal_file),
        positions_file=str(tmp_path / "positions.json"),
        reports_dir=str(tmp_path / "reports"),
    )

    assert data["latest_decision"]["journal_id"] == "paper-000001"
    agents = {item["agent_name"]: item for item in data["latest_decision_agents"]}
    assert agents["technical_trend_advisory_agent"]["opinion"] == "technical_trend_bearish"
    assert agents["technical_trend_advisory_agent"]["direction"] == "bearish"
    assert agents["technical_trend_advisory_agent"]["evidence_family"] == "price_trend"
    assert agents["meta_strategy_advisory_agent"]["direction"] == "bearish"
    assert agents["meta_strategy_advisory_agent"]["strategy"] == "futures_momentum"


def test_dashboard_exposes_crypto_real_decision_report(tmp_path):
    report_file = tmp_path / "crypto_report.json"
    report_file.write_text(
        json.dumps(
            {
                "generated_at": "2026-06-20T12:12:09",
                "summary": {"status": "review", "decisions_checked": 2},
                "decisions": [{"journal_id": "paper-000001", "symbol": "BTCUSD"}],
            }
        ),
        encoding="utf-8",
    )

    data = build_react_dashboard_data(
        journal_file=str(tmp_path / "journal.jsonl"),
        positions_file=str(tmp_path / "positions.json"),
        reports_dir=str(tmp_path / "reports"),
        crypto_decision_report_file=str(report_file),
    )

    assert data["crypto_real_decision_report"]["summary"]["status"] == "review"
    assert data["crypto_real_decision_report"]["decisions"][0]["symbol"] == "BTCUSD"
