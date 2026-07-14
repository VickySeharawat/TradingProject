from __future__ import annotations

import pytest

from trading_ai.execution_engine.live_control import OperatorApprovalStore


def reports():
    return (
        {"promotion_gate": {"passed": True}, "historical": {"metrics": {"total_trades": 100}}},
        {"passed": True, "authenticated": True, "checks": {"place_order": {"passed": True}}},
    )


def test_operator_approval_requires_exact_phrase_and_passed_evidence(tmp_path) -> None:
    store = OperatorApprovalStore(str(tmp_path / "approval.json"))
    validation, testnet = reports()

    with pytest.raises(ValueError, match="phrase"):
        store.approve("strategy", "yes", validation_report=validation, testnet_report=testnet)
    approval = store.approve(
        "strategy",
        "ENABLE LIVE strategy",
        validation_report=validation,
        testnet_report=testnet,
    )

    assert approval["approved"] is True
    assert store.current("strategy", validation_report=validation, testnet_report=testnet)["current"] is True


def test_approval_is_invalidated_when_validation_or_testnet_evidence_changes(tmp_path) -> None:
    store = OperatorApprovalStore(str(tmp_path / "approval.json"))
    validation, testnet = reports()
    store.approve("strategy", "ENABLE LIVE strategy", validation_report=validation, testnet_report=testnet)
    changed = {**validation, "historical": {"metrics": {"total_trades": 101}}}

    assert store.current("strategy", validation_report=changed, testnet_report=testnet)["current"] is False
    assert store.revoke(reason="test")["approved"] is False


def test_approval_is_invalidated_when_guard_evidence_changes(tmp_path) -> None:
    store = OperatorApprovalStore(str(tmp_path / "approval.json"))
    validation, testnet = reports()
    guard = {"reconciliation_clean": True, "data_fresh": True}
    store.approve(
        "strategy",
        "ENABLE LIVE strategy",
        validation_report=validation,
        testnet_report=testnet,
        guard_report=guard,
    )

    assert store.current("strategy", validation_report=validation, testnet_report=testnet, guard_report=guard)["current"] is True
    assert store.current(
        "strategy",
        validation_report=validation,
        testnet_report=testnet,
        guard_report={**guard, "data_fresh": False},
    )["current"] is False
    assert store.current("strategy", validation_report=validation, testnet_report=testnet)["current"] is False
