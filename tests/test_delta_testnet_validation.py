from __future__ import annotations

from trading_ai.execution_engine.testnet_validation import REQUIRED_TESTNET_CHECKS, TestnetValidationStore


def test_testnet_validation_requires_authenticated_evidence_for_every_lifecycle_check(tmp_path) -> None:
    store = TestnetValidationStore(str(tmp_path / "testnet.json"))
    store.initialize(base_url="https://testnet.invalid", authenticated=True)

    for check in REQUIRED_TESTNET_CHECKS[:-1]:
        store.record(check, passed=True, evidence={"case": check})
    incomplete = store.report()
    complete = store.record(REQUIRED_TESTNET_CHECKS[-1], passed=True, evidence={"clean": True})

    assert incomplete["passed"] is False
    assert incomplete["missing_checks"] == [REQUIRED_TESTNET_CHECKS[-1]]
    assert complete["passed"] is True
    assert complete["completed_at"] is not None


def test_simulated_or_failed_testnet_evidence_cannot_pass(tmp_path) -> None:
    store = TestnetValidationStore(str(tmp_path / "testnet.json"))
    store.initialize(base_url="https://testnet.invalid", authenticated=False)
    for check in REQUIRED_TESTNET_CHECKS:
        store.record(check, passed=check != "reconciliation")

    report = store.report()

    assert report["passed"] is False
    assert report["failed_checks"] == ["reconciliation"]
