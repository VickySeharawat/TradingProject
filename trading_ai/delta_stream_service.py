from __future__ import annotations

from dataclasses import asdict, replace
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import os
import hmac
from pathlib import Path
import signal
import subprocess
import sys
import time
from threading import Event, Lock, Thread
from types import SimpleNamespace
from typing import Any, Callable
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from trading_ai.agents.advisory import CryptoAdvisoryEngine
from trading_ai.bybit_derivatives_context import BybitDerivativesContext
from trading_ai.crypto_advisory_performance import (
    JsonlCryptoAgentPerformanceLedgerStore,
    summarize_crypto_agent_performance,
)
from trading_ai.crypto_candle_capture import JsonlCryptoCandleStore
from trading_ai.crypto_intelligence_capture import JsonlCryptoIntelligenceStore
from trading_ai.crypto_metric_history import (
    JsonlCryptoMetricHistoryStore,
    crypto_metric_history_features,
)
from trading_ai.crypto_real_decision_report import (
    run_crypto_real_decision_validation,
    write_crypto_real_decision_validation_report,
)
from trading_ai.data_engine.feature_engine import FeatureEngine
from trading_ai.execution_engine.exit_rules import ExitRuleConfig, ExitRuleEngine
from trading_ai.execution_engine.journal import TradeJournal
from trading_ai.execution_engine.mark_to_market import MarkToMarketEngine
from trading_ai.execution_engine.position_report import summarize_positions
from trading_ai.execution_engine.live_trade_guard import KillSwitchStore
from trading_ai.execution_engine.live_trade_guard import LiveGuardContext, LiveTradeGuard
from trading_ai.execution_engine.delta_client import DeltaClientConfig, DeltaRestClient
from trading_ai.execution_engine.delta_execution_adapter import DeltaExecutionAdapter
from trading_ai.execution_engine.delta_order_reconciler import ReconciliationReportStore
from trading_ai.execution_engine.delta_product_catalog import DeltaProductCatalogStore
from trading_ai.execution_engine.execution_alerts import ExecutionAlertStore
from trading_ai.execution_engine.order_intent import OrderIntentStore
from trading_ai.execution_engine.testnet_validation import TestnetValidationStore
from trading_ai.execution_engine.live_control import OperatorApprovalStore
from trading_ai.execution_engine.pnl_attribution import summarize_pnl_attribution
from trading_ai.execution_engine.positions import PaperPositionStore
from trading_ai.execution_engine.report import summarize_journal
from trading_ai.execution_engine.session_risk import summarize_session_risk
from trading_ai.market_data import DeltaPublicWebSocketConfig
from trading_ai.models import MarketContext, MarketSnapshot, TimeframeMarketFeatures
from trading_ai.config import live_trading_enabled
from trading_ai.strategy_profile import StrategyProfileStore, evaluate_strategy_profile
from trading_ai.strategy_builder import (
    IndicatorRegistry,
    ForwardPaperTracker,
    StrategyDefinitionStore,
    spread_pct,
    ValidationReportStore,
)
from trading_ai.strategy_builder.http import (
    handle_strategy_builder_get,
    handle_strategy_builder_post,
)
from trading_ai.strategy_builder.runtime import StrategyBuilderRuntimeService


CRYPTO_DECISION_REPORT_FILE = Path("reports/crypto_real_decision_validation.json")


def _env_bool(name: str) -> bool | None:
    value = os.getenv(name)
    if value is None or value.strip() == "":
        return None
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    return None


def _env_state(value: bool | None) -> str:
    if value is True:
        return "true"
    if value is False:
        return "false"
    return "unset_or_invalid"


class DeltaStreamManager:
    WEBSOCKET_URL = "wss://public-socket.india.delta.exchange"
    SYMBOLS = ("BTCUSD", "ETHUSD")
    PUBLIC_CHANNELS = ("ticker", "ob_l1", "funding_rate", "ob_l2", "trades")
    PUBLIC_SYMBOLLESS_CHANNELS = ("system_status",)

    def __init__(
        self,
        *,
        websocket_factory: Callable[..., Any] | None = None,
        journal_file: str = "data/delta_trade_journal.jsonl",
        positions_file: str = "data/delta_paper_positions.json",
        stop_loss: float = 1000.0,
        target: float = 2000.0,
        reconnect_delay_seconds: float = 1.0,
        runner_controller: DeltaPaperRunnerController | None = None,
        agent_performance_file: str = "data/delta_agent_performance.jsonl",
        candle_file: str = "data/delta_crypto_mark_candles.jsonl",
        metric_history_file: str = "data/delta_crypto_metric_history.jsonl",
        intelligence_file: str = "data/delta_intelligence_observations.jsonl",
        rest_l2_fetcher: Callable[[str], dict] | None = None,
        external_derivatives_context: Any | None = None,
        trade_flow_window_seconds: int = 300,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.websocket_factory = websocket_factory or self._default_websocket_factory
        self.journal_file = journal_file
        self.positions_file = positions_file
        self.stop_loss = stop_loss
        self.target = target
        self.reconnect_delay_seconds = reconnect_delay_seconds
        self.runner_controller = runner_controller or DeltaPaperRunnerController()
        self.agent_performance_file = agent_performance_file
        self.candle_file = candle_file
        self.metric_history_file = metric_history_file
        self.intelligence_file = intelligence_file
        self.rest_l2_fetcher = rest_l2_fetcher
        self.external_derivatives_context = external_derivatives_context
        self.trade_flow_window_seconds = trade_flow_window_seconds
        self.clock = clock
        self.public_ws_config = DeltaPublicWebSocketConfig(url=self.WEBSOCKET_URL)
        self.quotes: dict[str, dict[str, Any]] = {}
        self.socket_open = False
        self.last_error: str | None = None
        self.last_connected_at: str | None = None
        self.exchange_status: str | None = None
        self.exchange_event: str | None = None
        self._socket: Any | None = None
        self._stopped = Event()
        self._lock = Lock()
        self._cache_lock = Lock()
        self._journal_rows_cache: list[dict[str, Any]] = []
        self._journal_offset = 0
        self._journal_remainder = b""
        self._performance_cache_key: tuple[int, int] | None = None
        self._performance_rows_cache = []
        self._metric_cache_key: tuple[int, int] | None = None
        self._metric_rows_cache = []
        self._intelligence_cache_key: tuple[int, int] | None = None
        self._intelligence_rows_cache: list[dict[str, Any]] = []
        self._dashboard_intelligence: dict[str, Any] = {}
        self._dashboard_agent_performance = summarize_crypto_agent_performance([])
        self.crypto_feature_engine = FeatureEngine()
        self._prime_crypto_feature_engine()
        self.crypto_advisory_engine = CryptoAdvisoryEngine()
        self.strategy_profiles = StrategyProfileStore()
        self.strategy_builder = StrategyDefinitionStore()
        self.indicator_registry = IndicatorRegistry()
        self.live_kill_switch = KillSwitchStore()
        self.forward_paper_tracker = ForwardPaperTracker("data/strategy_builder/forward_paper.json")
        self.validation_reports = ValidationReportStore()
        self.testnet_validation = TestnetValidationStore()
        self.strategy_builder_service = StrategyBuilderRuntimeService(
            strategy_profiles=self.strategy_profiles,
            strategy_builder=self.strategy_builder,
            indicator_registry=self.indicator_registry,
            validation_reports=self.validation_reports,
            forward_paper_tracker=self.forward_paper_tracker,
            testnet_validation=self.testnet_validation,
            candle_file=self.candle_file,
            intelligence_provider=self._cached_dashboard_intelligence,
        )
        self.operator_approval = OperatorApprovalStore()
        self.reconciliation_reports = ReconciliationReportStore()
        self.execution_alerts = ExecutionAlertStore()
        self.crypto_mark_history: dict[str, list[float]] = {}
        self.trade_flow_events: dict[str, list[tuple[float, float, bool]]] = {}

    def start(self) -> None:
        self._stopped.clear()
        self._read_journal_rows_cached()
        if self.external_derivatives_context is not None:
            self.external_derivatives_context.start()
        Thread(target=self._run_forever, daemon=True).start()
        Thread(target=self._refresh_dashboard_context_loop, daemon=True).start()

    def health(self) -> dict[str, Any]:
        with self._lock:
            return {
                "websocket_url": self.WEBSOCKET_URL,
                "socket_open": self.socket_open,
                "symbols": list(self.SYMBOLS),
                "cached_symbols": sorted(self.quotes),
                "last_connected_at": self.last_connected_at,
                "last_error": self.last_error,
                "exchange_status": self.exchange_status,
                "exchange_event": self.exchange_event,
                "external_derivatives_context": (
                    "active" if self.external_derivatives_context is not None else "disabled"
                ),
            }

    def cached_quotes(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            return {
                symbol: dict(quote)
                | {
                    "exchange_status": self.exchange_status,
                    "exchange_event": self.exchange_event,
                }
                for symbol, quote in self.quotes.items()
            }

    def dashboard(self) -> dict[str, Any]:
        journal_rows = self._read_journal_rows_cached()
        journal = summarize_journal(journal_rows)
        position_store = PaperPositionStore(self.positions_file)
        positions = position_store.read_all()
        open_positions = position_store.open_positions()
        mtm = MarkToMarketEngine(_CachedDeltaPriceProvider(self)).mark_positions(
            open_positions
        )
        active_profile = self.strategy_profiles.active_profile("crypto")
        exit_params = active_profile.exit_strategy.parameters
        exits = ExitRuleEngine(
            ExitRuleConfig(
                stop_loss=active_profile.risk_limits.stop_loss,
                target=active_profile.risk_limits.target,
                min_hold_bars=int(exit_params.get("min_hold_bars", 5)),
                atr_stop_multiplier=float(exit_params.get("atr_stop_multiplier", 2.0)),
                atr_target_multiplier=float(exit_params.get("atr_target_multiplier", 3.0)),
                signal_exit_enabled=active_profile.exit_strategy.name != "fixed",
                exit_strategy=active_profile.exit_strategy.name,
                risk_reward_mode=active_profile.exit_strategy.risk_reward_mode,
            )
        ).evaluate(mtm)
        session_risk = summarize_session_risk(
            journal,
            positions,
            mtm,
            stop_loss=self.stop_loss,
        )
        intelligence = self._cached_dashboard_intelligence()
        strategy_profile_scores = {
            symbol: row["strategy_profile_score"]
            for symbol, row in intelligence.items()
            if isinstance(row, dict) and "strategy_profile_score" in row
        }
        return {
            "journal": asdict(journal),
            "recent_decisions": list(reversed(journal_rows[-20:])),
            "latest_decision": journal_rows[-1] if journal_rows else None,
            "latest_accepted_decision": next(
                (
                    row
                    for row in reversed(journal_rows)
                    if row.get("approved") or row.get("status") == "PAPER_ORDER_CREATED"
                ),
                None,
            ),
            "positions": asdict(summarize_positions(positions)),
            "paper_positions": positions,
            "mtm": asdict(mtm),
            "symbol_exposure": _summarize_crypto_exposure(
                open_positions,
                asdict(mtm)["positions"],
                stop_loss=self.stop_loss,
            ),
            "exits": asdict(exits),
            "session_risk": asdict(session_risk)
            | {"total_pnl": session_risk.total_pnl},
            "risk_config": {
                "stop_loss": active_profile.risk_limits.stop_loss,
                "target": active_profile.risk_limits.target,
                "exit_strategy": active_profile.exit_strategy.name,
                "risk_reward_mode": active_profile.exit_strategy.risk_reward_mode,
            },
            "strategy_profile": self.get_strategy_profile(),
            "strategy_profile_scores": strategy_profile_scores,
            "runner": self.runner_controller.status(),
            "intelligence": intelligence,
            "agent_performance": self._cached_agent_performance(),
            "pnl_attribution": summarize_pnl_attribution(journal_rows, positions),
            "crypto_real_decision_report": _read_json_file(CRYPTO_DECISION_REPORT_FILE),
            "live_guard": self.get_live_guard_status(),
            "forward_paper": self.forward_paper_tracker.report(),
            "testnet_validation": self.testnet_validation.report(),
        }

    def get_strategy_profile(self) -> dict[str, Any]:
        return self.strategy_profiles.load()

    def update_strategy_profile(self, body: dict[str, Any]) -> dict[str, Any]:
        return self.strategy_profiles.save(body)

    def get_strategy_builder(self) -> dict[str, Any]:
        return self.strategy_builder_service.get_active()

    def list_strategy_builders(self) -> dict[str, Any]:
        return self.strategy_builder_service.list_definitions()

    def get_strategy_builder_indicators(self) -> dict[str, Any]:
        return self.strategy_builder_service.indicators()

    def get_strategy_builder_schema(self) -> dict[str, Any]:
        return self.strategy_builder_service.schema_metadata()

    def get_strategy_builder_templates(self) -> dict[str, Any]:
        return self.strategy_builder_service.templates()

    def get_live_guard_status(self) -> dict[str, Any]:
        definition = self.get_strategy_builder()
        strategy_id = str(definition["id"])
        validation = self.validation_reports.load(strategy_id) or {}
        testnet = self.testnet_validation.report()
        reconciliation = self.reconciliation_reports.load()
        product_resolution = self._strategy_product_resolution(definition)
        api_safety = self._delta_api_safety_status()
        data_freshness = self._strategy_data_freshness(definition)
        risk_limits = self._strategy_risk_limit_status(definition)
        production_adapter = self._production_adapter_status(
            definition=definition,
            validation=validation,
            testnet=testnet,
            reconciliation=reconciliation,
            product_resolution=product_resolution,
            api_safety=api_safety,
            data_freshness=data_freshness,
            risk_limits=risk_limits,
        )
        guard_evidence = self._live_guard_approval_evidence(
            validation=validation,
            testnet=testnet,
            reconciliation=reconciliation,
            product_resolution=product_resolution,
            api_safety=api_safety,
            data_freshness=data_freshness,
            risk_limits=risk_limits,
            production_adapter_attached=production_adapter["attached"],
        )
        approval = self.operator_approval.current(
            strategy_id,
            validation_report=validation,
            testnet_report=testnet,
            guard_report=guard_evidence,
        )
        checks = {
            "global_live_switch": live_trading_enabled(),
            "validation_passed": bool(validation.get("promotion_gate", {}).get("passed", False)),
            "product_ids_resolved": bool(product_resolution.get("resolved", False)),
            "api_trade_permission": api_safety["api_trade_permission"],
            "api_withdrawal_disabled": api_safety["api_withdrawal_disabled"],
            "ip_whitelisted": api_safety["ip_whitelisted"],
            "testnet_passed": bool(testnet.get("passed", False)),
            "operator_approved": bool(approval.get("current", False)),
            "kill_switch_off": not self.live_kill_switch.engaged(),
            "reconciliation_clean": bool(reconciliation.get("clean", False)),
            "stream_healthy": bool(self.health().get("socket_open", False)),
            "data_fresh": data_freshness["fresh"],
            "risk_limits_configured": risk_limits["configured"],
            "production_adapter_attached": production_adapter["attached"],
        }
        failed = [name for name, passed in checks.items() if not passed]
        approval_checks = {
            name: checks[name]
            for name in (
                "global_live_switch",
                "validation_passed",
                "product_ids_resolved",
                "api_trade_permission",
                "api_withdrawal_disabled",
                "ip_whitelisted",
                "testnet_passed",
                "kill_switch_off",
                "reconciliation_clean",
                "stream_healthy",
                "data_fresh",
                "risk_limits_configured",
                "production_adapter_attached",
            )
        }
        approval_blockers = [name for name, passed in approval_checks.items() if not passed]
        return {
            "strategy_id": strategy_id,
            "live_available": all(checks.values()),
            "live_enabled": False,
            "checks": checks,
            "approval_checks": approval_checks,
            "approval_blockers": approval_blockers,
            "global_live_switch": checks["global_live_switch"],
            "kill_switch_engaged": self.live_kill_switch.engaged(),
            "can_operator_approve": not approval_blockers,
            "operator_approved": checks["operator_approved"],
            "testnet_validated": checks["testnet_passed"],
            "reconciliation_clean": checks["reconciliation_clean"],
            "production_adapter_attached": checks["production_adapter_attached"],
            "api_safety": api_safety,
            "data_freshness": data_freshness,
            "risk_limits": risk_limits,
            "product_catalog": product_resolution,
            "production_adapter": production_adapter,
            "reconciliation": reconciliation,
            "failed_checks": failed,
            "confirmation_phrase": self.operator_approval.confirmation_phrase(strategy_id),
            "reason": "Live blocked: " + ", ".join(failed) + "." if failed else "Live execution readiness checks passed.",
        }

    def _live_guard_approval_evidence(
        self,
        *,
        validation: dict[str, Any],
        testnet: dict[str, Any],
        reconciliation: dict[str, Any],
        product_resolution: dict[str, Any],
        api_safety: dict[str, Any],
        data_freshness: dict[str, Any],
        risk_limits: dict[str, Any],
        production_adapter_attached: bool,
    ) -> dict[str, Any]:
        return {
            "validation_passed": bool(validation.get("promotion_gate", {}).get("passed", False)),
            "testnet_passed": bool(testnet.get("passed", False)),
            "reconciliation_clean": bool(reconciliation.get("clean", False)),
            "product_ids_resolved": bool(product_resolution.get("resolved", False)),
            "api_safety": {
                "api_trade_permission": api_safety["api_trade_permission"],
                "api_withdrawal_disabled": api_safety["api_withdrawal_disabled"],
                "ip_whitelisted": api_safety["ip_whitelisted"],
            },
            "data_fresh": data_freshness["fresh"],
            "risk_limits_configured": risk_limits["configured"],
            "global_live_switch": live_trading_enabled(),
            "kill_switch_off": not self.live_kill_switch.engaged(),
            "stream_healthy": bool(self.health().get("socket_open", False)),
            "production_adapter_attached": bool(production_adapter_attached),
        }

    def _production_adapter_status(
        self,
        *,
        definition: dict[str, Any],
        validation: dict[str, Any],
        testnet: dict[str, Any],
        reconciliation: dict[str, Any],
        product_resolution: dict[str, Any],
        api_safety: dict[str, Any],
        data_freshness: dict[str, Any],
        risk_limits: dict[str, Any],
    ) -> dict[str, Any]:
        environment = os.getenv("DELTA_ENVIRONMENT", "testnet").strip().lower()
        base_url = os.getenv("DELTA_PRODUCTION_BASE_URL") or os.getenv("DELTA_BASE_URL") or ""
        api_key = os.getenv("DELTA_API_KEY", "")
        api_secret = os.getenv("DELTA_API_SECRET", "")
        blockers: list[str] = []
        if environment != "production":
            blockers.append("delta_environment_not_production")
        if not live_trading_enabled():
            blockers.append("global_live_switch")
        if not api_key:
            blockers.append("delta_api_key")
        if not api_secret:
            blockers.append("delta_api_secret")
        if not base_url.startswith("https://"):
            blockers.append("production_base_url_https")
        if "testnet" in base_url.lower():
            blockers.append("production_base_url_not_testnet")
        if not product_resolution.get("resolved", False):
            blockers.append("product_ids_resolved")
        catalog = None
        try:
            catalog = DeltaProductCatalogStore().load()
        except Exception as exc:
            blockers.append("product_catalog_loadable")
            catalog_error = str(exc)
        else:
            catalog_error = None

        adapter_ready = False
        if not blockers and catalog is not None:
            try:
                client = DeltaRestClient(
                    DeltaClientConfig(
                        api_key=api_key,
                        api_secret=api_secret,
                        base_url=base_url,
                        environment="production",
                    )
                )
                DeltaExecutionAdapter(
                    client,
                    OrderIntentStore(os.getenv("DELTA_ORDER_INTENTS_FILE") or "data/delta_order_intents.jsonl"),
                    live_guard=LiveTradeGuard(
                        lambda: self._production_live_guard_context(
                            validation=validation,
                            testnet=testnet,
                            reconciliation=reconciliation,
                            api_safety=api_safety,
                            data_freshness=data_freshness,
                            risk_limits=risk_limits,
                        ),
                        self.live_kill_switch,
                    ),
                    product_catalog=catalog,
                    risk_evaluator=self._production_order_risk_evaluator,
                    alerts=self.execution_alerts,
                )
                adapter_ready = True
            except Exception as exc:
                blockers.append("adapter_constructable")
                catalog_error = str(exc)

        return {
            "attached": adapter_ready,
            "environment": environment or "unset",
            "base_url_configured": bool(base_url),
            "credentials_configured": bool(api_key and api_secret),
            "risk_evaluator_attached": adapter_ready,
            "live_guard_attached": adapter_ready,
            "product_catalog_attached": adapter_ready,
            "blockers": blockers,
            "error": catalog_error,
            "source": "environment_and_local_catalog",
        }

    def _production_live_guard_context(
        self,
        *,
        validation: dict[str, Any],
        testnet: dict[str, Any],
        reconciliation: dict[str, Any],
        api_safety: dict[str, Any],
        data_freshness: dict[str, Any],
        risk_limits: dict[str, Any],
    ) -> LiveGuardContext:
        failed_limits = risk_limits.get("failed_limits") or []
        return LiveGuardContext(
            strategy_status="live_enabled" if live_trading_enabled() else "live_locked",
            auto_trade_enabled=False,
            api_trade_permission=api_safety["api_trade_permission"],
            api_withdrawal_permission=not api_safety["api_withdrawal_disabled"],
            ip_whitelisted=api_safety["ip_whitelisted"],
            promotion_passed=bool(validation.get("promotion_gate", {}).get("passed", False)) and bool(testnet.get("passed", False)),
            websocket_healthy=bool(self.health().get("socket_open", False)),
            rest_healthy=True,
            reconciliation_clean=bool(reconciliation.get("clean", False)),
            data_fresh=data_freshness["fresh"],
            daily_loss=0.0,
            max_daily_loss=1.0 if "max_daily_loss" not in failed_limits else 0.0,
            open_risk=0.0,
            max_open_risk=1.0 if "max_open_risk" not in failed_limits else 0.0,
            margin_usage_pct=0.0,
            max_margin_usage_pct=1.0,
            leverage=1.0,
            max_leverage=1.0,
        )

    @staticmethod
    def _production_order_risk_evaluator(_intent) -> dict[str, Any]:
        return {
            "allowed": False,
            "failed_checks": ["strategy_builder_live_order_submission_disabled"],
        }

    def _delta_api_safety_status(self) -> dict[str, Any]:
        trade_permission = _env_bool("DELTA_API_TRADE_PERMISSION")
        withdrawal_permission = _env_bool("DELTA_API_WITHDRAWAL_PERMISSION")
        ip_whitelisted = _env_bool("DELTA_API_IP_WHITELISTED")
        return {
            "api_trade_permission": trade_permission is True,
            "api_withdrawal_disabled": withdrawal_permission is False,
            "ip_whitelisted": ip_whitelisted is True,
            "source": "environment",
            "details": {
                "DELTA_API_TRADE_PERMISSION": _env_state(trade_permission),
                "DELTA_API_WITHDRAWAL_PERMISSION": _env_state(withdrawal_permission),
                "DELTA_API_IP_WHITELISTED": _env_state(ip_whitelisted),
            },
        }

    def _strategy_data_freshness(self, definition: dict[str, Any]) -> dict[str, Any]:
        risk_policy = definition.get("risk_policy") or {}
        max_age = float(risk_policy.get("max_stale_data_seconds") or 30)
        symbols = list(definition.get("symbols") or self.SYMBOLS)
        now = datetime.now()
        rows: dict[str, dict[str, Any]] = {}
        with self._lock:
            quotes = {symbol: dict(self.quotes.get(symbol) or {}) for symbol in symbols}
        for symbol in symbols:
            quote = quotes.get(symbol) or {}
            timestamp = quote.get("received_at") or quote.get("timestamp")
            age: float | None = None
            if timestamp:
                try:
                    age = max(0.0, (now - _datetime_value(timestamp)).total_seconds())
                except (TypeError, ValueError, OSError):
                    age = None
            rows[symbol] = {
                "age_seconds": age,
                "max_age_seconds": max_age,
                "fresh": age is not None and age <= max_age,
            }
        return {
            "fresh": bool(rows) and all(row["fresh"] for row in rows.values()),
            "symbols": rows,
            "source": "stream_cache",
        }

    def _strategy_risk_limit_status(self, definition: dict[str, Any]) -> dict[str, Any]:
        active_profile = self.strategy_profiles.active_profile("crypto")
        policy = dict(asdict(active_profile.risk_limits))
        policy.update(definition.get("risk_policy") or {})
        required = {
            "stop_loss": policy.get("stop_loss"),
            "target": policy.get("target"),
            "max_position_value": policy.get("max_position_value"),
            "max_loss_per_trade": policy.get("max_loss_per_trade"),
            "max_daily_loss": policy.get("max_daily_loss"),
            "max_open_positions": policy.get("max_open_positions"),
            "max_trades_per_day": policy.get("max_trades_per_day"),
            "max_open_risk": policy.get("max_open_risk"),
        }
        failed = [
            name
            for name, value in required.items()
            if value is None or float(value) <= 0
        ]
        return {
            "configured": not failed,
            "failed_limits": failed,
            "source": "strategy_or_active_profile",
        }

    def update_live_kill_switch(self, body: dict[str, Any]) -> dict[str, Any]:
        if "engaged" not in body:
            raise ValueError("Kill switch update requires engaged=true/false.")
        self.live_kill_switch.set(bool(body["engaged"]), reason=str(body.get("reason") or "operator"))
        return self.get_live_guard_status()

    def update_operator_approval(self, body: dict[str, Any]) -> dict[str, Any]:
        definition = self.get_strategy_builder()
        strategy_id = str(definition["id"])
        if body.get("approved") is False:
            self.operator_approval.revoke(reason=str(body.get("reason") or "operator"))
            return self.get_live_guard_status()
        status = self.get_live_guard_status()
        if status.get("approval_blockers"):
            raise ValueError("Live approval blocked: " + ", ".join(status["approval_blockers"]))
        validation = self.validation_reports.load(strategy_id) or {}
        testnet = self.testnet_validation.report()
        reconciliation = self.reconciliation_reports.load()
        product_resolution = self._strategy_product_resolution(definition)
        api_safety = self._delta_api_safety_status()
        data_freshness = self._strategy_data_freshness(definition)
        risk_limits = self._strategy_risk_limit_status(definition)
        production_adapter = self._production_adapter_status(
            definition=definition,
            validation=validation,
            testnet=testnet,
            reconciliation=reconciliation,
            product_resolution=product_resolution,
            api_safety=api_safety,
            data_freshness=data_freshness,
            risk_limits=risk_limits,
        )
        guard_evidence = self._live_guard_approval_evidence(
            validation=validation,
            testnet=testnet,
            reconciliation=reconciliation,
            product_resolution=product_resolution,
            api_safety=api_safety,
            data_freshness=data_freshness,
            risk_limits=risk_limits,
            production_adapter_attached=production_adapter["attached"],
        )
        self.operator_approval.approve(
            strategy_id,
            str(body.get("confirmation") or ""),
            validation_report=validation,
            testnet_report=testnet,
            guard_report=guard_evidence,
        )
        return self.get_live_guard_status()

    def run_live_guard_heartbeat(self) -> dict[str, Any]:
        status = self.get_live_guard_status()
        unhealthy = [
            name
            for name in ("stream_healthy", "reconciliation_clean")
            if name in status.get("failed_checks", [])
        ]
        engaged = False
        # A missing switch file is treated as engaged by the guard, but the
        # heartbeat still persists and audits that fail-safe state explicitly.
        missing_switch_state = not self.live_kill_switch.file_path.exists()
        if unhealthy and (missing_switch_state or not status.get("kill_switch_engaged", False)):
            reason = "auto_heartbeat_" + "_".join(unhealthy)
            self.live_kill_switch.set(True, reason=reason)
            self.execution_alerts.emit(
                "auto_kill_switch_engaged",
                "Live guard heartbeat engaged the kill switch.",
                severity="critical",
                context={"failed_checks": unhealthy},
            )
            status = self.get_live_guard_status()
            engaged = True
        return {
            **status,
            "heartbeat": {
                "engaged_kill_switch": engaged,
                "unhealthy_checks": unhealthy,
            },
        }

    def _strategy_product_resolution(self, definition: dict[str, Any]) -> dict[str, Any]:
        symbols = [str(symbol) for symbol in (definition.get("symbols") or self.SYMBOLS) if symbol]
        try:
            catalog = DeltaProductCatalogStore().load()
        except Exception as exc:
            return {
                "resolved": False,
                "symbols": symbols,
                "products": {},
                "missing_symbols": symbols,
                "reason": f"Delta product catalog unavailable: {exc}",
            }
        products = {}
        missing = []
        for symbol in symbols:
            product = catalog.by_symbol.get(symbol)
            if product is None:
                missing.append(symbol)
            else:
                products[symbol] = product.to_dict()
        return {
            "resolved": not missing and bool(symbols),
            "symbols": symbols,
            "products": products,
            "missing_symbols": missing,
            "reason": "All strategy symbols have Delta product IDs." if not missing and symbols else "Missing Delta product IDs for strategy symbols.",
        }

    def update_strategy_builder(self, body: dict[str, Any]) -> dict[str, Any]:
        return self.strategy_builder_service.update(body)

    def clone_strategy_builder(self, body: dict[str, Any]) -> dict[str, Any]:
        return self.strategy_builder_service.clone(body)

    def archive_strategy_builder(self, body: dict[str, Any]) -> dict[str, Any]:
        return self.strategy_builder_service.archive(body)

    def migrate_strategy_builder_v2(self, body: dict[str, Any]) -> dict[str, Any]:
        return self.strategy_builder_service.migrate_v2(body)

    def apply_strategy_builder_template(self, body: dict[str, Any]) -> dict[str, Any]:
        return self.strategy_builder_service.template_draft(body)

    def preview_strategy_builder(self, body: dict[str, Any]) -> dict[str, Any]:
        return self.strategy_builder_service.preview(body)

    def replay_strategy_builder(self, body: dict[str, Any]) -> dict[str, Any]:
        return self.strategy_builder_service.replay(body)

    def compare_strategy_builder(self, body: dict[str, Any]) -> dict[str, Any]:
        return self.strategy_builder_service.compare(body)

    def backtest_strategy_builder(self, body: dict[str, Any]) -> dict[str, Any]:
        return self.strategy_builder_service.backtest(body)

    def walk_forward_strategy_builder(self, body: dict[str, Any]) -> dict[str, Any]:
        return self.strategy_builder_service.walk_forward(body)

    def get_strategy_validation_report(self) -> dict[str, Any]:
        return self.strategy_builder_service.validation_report()

    def refresh_crypto_decision_report(self, body: dict[str, Any] | None = None) -> dict[str, Any]:
        body = body or {}
        limit = max(1, min(int(body.get("limit", 6)), 20))
        report = run_crypto_real_decision_validation(
            journal_file=self.journal_file,
            candle_file=self.candle_file,
            intelligence_file=self.intelligence_file,
            profile_file=str(self.strategy_profiles.file_path),
            builder_file=str(self.strategy_builder.file_path),
            symbols=self.SYMBOLS,
            limit=limit,
        )
        write_crypto_real_decision_validation_report(
            report,
            json_file=str(CRYPTO_DECISION_REPORT_FILE),
            markdown_file="reports/crypto_real_decision_validation.md",
        )
        return report

    def close_paper_position(self, position_id: str) -> dict[str, Any]:
        position_store = PaperPositionStore(self.positions_file)
        matches = [
            position
            for position in position_store.open_positions()
            if position.get("position_id") == position_id
        ]
        if not matches:
            raise ValueError(f"Open paper position not found: {position_id}")
        mark = MarkToMarketEngine(_CachedDeltaPriceProvider(self)).mark_positions(
            matches
        ).positions[0]
        if mark.errors:
            raise ValueError(
                "Cannot close paper position because pricing failed: "
                + " | ".join(mark.errors)
            )
        return position_store.close(
            position_id=position_id,
            exit_reason="manual_exit",
            realized_pnl=mark.unrealized_pnl,
        ).to_dict()

    def clear_paper_trades(self) -> dict[str, Any]:
        journal_path = Path(self.journal_file)
        positions_path = Path(self.positions_file)
        cleared_journal_rows = len(self._read_journal_rows_cached())
        cleared_position_rows = len(PaperPositionStore(self.positions_file).read_all())
        journal_path.parent.mkdir(parents=True, exist_ok=True)
        positions_path.parent.mkdir(parents=True, exist_ok=True)
        journal_path.write_text("", encoding="utf-8")
        positions_path.write_text("[]\n", encoding="utf-8")
        with self._cache_lock:
            self._journal_rows_cache = []
            self._journal_offset = 0
            self._journal_remainder = b""
        return {
            "status": "cleared",
            "journal_file": str(journal_path),
            "positions_file": str(positions_path),
            "cleared_journal_rows": cleared_journal_rows,
            "cleared_position_rows": cleared_position_rows,
            "runner_active": bool(self.runner_controller.status().get("active")),
        }

    def crypto_intelligence(
        self,
        *,
        performance_summary: dict[str, Any] | None = None,
        refresh_depth: bool = True,
    ) -> dict[str, Any]:
        intelligence = {}
        performance_summary = performance_summary or summarize_crypto_agent_performance(
            self._performance_rows_cached()
        )
        self.crypto_advisory_engine.update_reliability(performance_summary)
        metric_rows = self._metric_rows_cached()
        peer_correlation = self._crypto_btc_eth_correlation()
        active_profile = self.strategy_profiles.active_profile("crypto")
        for symbol, quote in sorted(self.cached_quotes().items()):
            try:
                if refresh_depth:
                    self._refresh_rest_top15_depth(symbol)
                quote = self.cached_quotes().get(symbol, quote)
                mark_history = self._crypto_mark_history_features(symbol)
                candle_history = self._crypto_candle_history_features(symbol)
                metric_history = crypto_metric_history_features(metric_rows, symbol)
                external_context = (
                    self.external_derivatives_context.snapshot(symbol)
                    if self.external_derivatives_context is not None
                    else {}
                )
                context = _crypto_context_from_cached_quote(
                    symbol,
                    quote,
                    peer_correlation=peer_correlation,
                    mark_history=mark_history,
                    candle_history=candle_history,
                    metric_history=metric_history,
                    external_context=external_context,
                )
                features = self.crypto_feature_engine.build(context)
                features = replace(
                    features,
                    timeframe_market=self._crypto_timeframe_market_features(
                        symbol,
                        context,
                        features,
                    ),
                )
                strategy_profile_score = evaluate_strategy_profile(
                    active_profile,
                    features,
                )
                intelligence[symbol] = {
                    "captured_at": context.snapshot.timestamp.isoformat(),
                    "features": {
                        "mark_price": context.snapshot.mark_price,
                        "best_bid": context.snapshot.best_bid,
                        "best_ask": context.snapshot.best_ask,
                        "spread_pct": spread_pct(context.snapshot.best_bid, context.snapshot.best_ask),
                        "basis_pct": features.crypto_basis_pct,
                        "funding_rate": features.crypto_funding_rate,
                        "oi": features.crypto_oi,
                        "oi_change": features.crypto_oi_change,
                        "turnover": features.crypto_turnover,
                        "turnover_change": features.crypto_turnover_change,
                        "depth_imbalance": features.order_book_imbalance,
                        "depth_imbalance_change": features.crypto_depth_imbalance_change,
                        "session_return_pct": features.crypto_session_return_pct,
                        "btc_eth_correlation": features.crypto_btc_eth_correlation,
                        "mark_history_count": features.crypto_mark_history_count,
                        "bounded_return_pct": features.crypto_bounded_return_pct,
                        "bounded_volatility_pct": features.crypto_bounded_volatility_pct,
                        "candle_history_count": features.crypto_candle_history_count,
                        "candle_return_pct": features.crypto_candle_return_pct,
                        "candle_volatility_pct": features.crypto_candle_volatility_pct,
                        "top15_depth_available": features.crypto_top15_depth_available,
                        "top15_depth_imbalance": features.crypto_top15_depth_imbalance,
                        "top15_bid_quantity": features.crypto_top15_bid_quantity,
                        "top15_ask_quantity": features.crypto_top15_ask_quantity,
                        "top15_depth_source": quote.get("top15_depth_source"),
                        "trade_flow_available": features.crypto_trade_flow_available,
                        "aggressive_buy_volume": features.crypto_aggressive_buy_volume,
                        "aggressive_sell_volume": features.crypto_aggressive_sell_volume,
                        "trade_flow_imbalance": features.crypto_trade_flow_imbalance,
                        "trade_flow_window_seconds": features.crypto_trade_flow_window_seconds,
                        "funding_history_count": features.crypto_funding_history_count,
                        "funding_percentile": features.crypto_funding_percentile,
                        "oi_history_count": features.crypto_oi_history_count,
                        "oi_percentile": features.crypto_oi_percentile,
                        "exchange_status": features.crypto_exchange_status or self.exchange_status,
                        "exchange_event": features.crypto_exchange_event or self.exchange_event,
                        "long_account_ratio": features.crypto_long_account_ratio,
                        "short_account_ratio": features.crypto_short_account_ratio,
                        "long_liquidation_notional": features.crypto_long_liquidation_notional,
                        "short_liquidation_notional": features.crypto_short_liquidation_notional,
                        "liquidation_window_seconds": features.crypto_liquidation_window_seconds,
                    },
                    "advisory_signals": [
                        asdict(signal)
                        for signal in self.crypto_advisory_engine.analyze(context, features)
                    ],
                    "strategy_profile_score": strategy_profile_score.to_dict(),
                }
            except Exception as exc:
                intelligence[symbol] = {"error": str(exc), "advisory_signals": []}
        return intelligence

    def _refresh_dashboard_context_loop(self) -> None:
        while not self._stopped.is_set():
            try:
                performance = summarize_crypto_agent_performance(
                    self._performance_rows_cached()
                )
                intelligence = self.crypto_intelligence(
                    performance_summary=performance,
                    refresh_depth=True,
                )
                with self._cache_lock:
                    self._dashboard_agent_performance = performance
                    self._dashboard_intelligence = intelligence
            except Exception as exc:
                with self._lock:
                    self.last_error = f"Dashboard intelligence refresh failed: {exc}"
            if self._stopped.wait(15):
                return

    def _cached_dashboard_intelligence(self) -> dict[str, Any]:
        with self._cache_lock:
            return dict(self._dashboard_intelligence)

    def _cached_agent_performance(self) -> dict[str, Any]:
        with self._cache_lock:
            return dict(self._dashboard_agent_performance)

    def _read_journal_rows_cached(self) -> list[dict[str, Any]]:
        path = Path(self.journal_file)
        if not path.exists():
            return []
        with self._cache_lock:
            size = path.stat().st_size
            if size < self._journal_offset:
                self._journal_rows_cache = []
                self._journal_offset = 0
                self._journal_remainder = b""
            if size > self._journal_offset:
                with path.open("rb") as journal_file:
                    journal_file.seek(self._journal_offset)
                    payload = journal_file.read(size - self._journal_offset)
                chunks = (self._journal_remainder + payload).splitlines(keepends=True)
                self._journal_remainder = b""
                if chunks and not chunks[-1].endswith((b"\n", b"\r")):
                    self._journal_remainder = chunks.pop()
                for line in chunks:
                    if line.strip():
                        self._journal_rows_cache.append(json.loads(line))
                self._journal_offset = size
            return list(self._journal_rows_cache)

    def _performance_rows_cached(self):
        path = Path(self.agent_performance_file)
        key = _file_cache_key(path)
        with self._cache_lock:
            if key == self._performance_cache_key:
                return list(self._performance_rows_cache)
        rows = (
            JsonlCryptoAgentPerformanceLedgerStore(path).read_all()
            if key is not None
            else []
        )
        with self._cache_lock:
            self._performance_rows_cache = rows
            self._performance_cache_key = key
            return list(rows)

    def _metric_rows_cached(self):
        path = Path(self.metric_history_file)
        key = _file_cache_key(path)
        with self._cache_lock:
            if key == self._metric_cache_key:
                return list(self._metric_rows_cache)
        rows = (
            JsonlCryptoMetricHistoryStore(path).read_all()
            if key is not None
            else []
        )
        with self._cache_lock:
            self._metric_rows_cache = rows
            self._metric_cache_key = key
            return list(rows)

    def _intelligence_rows_cached(self) -> list[dict[str, Any]]:
        path = Path(self.intelligence_file)
        key = _file_cache_key(path)
        with self._cache_lock:
            if key == self._intelligence_cache_key:
                return list(self._intelligence_rows_cache)
        rows = (
            JsonlCryptoIntelligenceStore(str(path)).read_all()
            if key is not None
            else []
        )
        with self._cache_lock:
            self._intelligence_rows_cache = rows
            self._intelligence_cache_key = key
            return list(rows)

    def _prime_crypto_feature_engine(self) -> None:
        snapshots: list[MarketSnapshot] = []
        store = JsonlCryptoCandleStore(self.candle_file)
        for symbol in self.SYMBOLS:
            candles = store.read_symbol(symbol)
            candles.sort(key=lambda candle: candle.interval_start)
            snapshots.extend(candle.to_snapshot() for candle in candles[-1500:])
        if snapshots:
            self.crypto_feature_engine.prime(snapshots)

    def _crypto_timeframe_market_features(
        self,
        symbol: str,
        context: MarketContext,
        features,
    ) -> dict[str, TimeframeMarketFeatures]:
        now = context.snapshot.timestamp
        history = []
        for row in self._intelligence_rows_cached():
            if row.get("symbol") != symbol:
                continue
            captured_at = _observation_datetime(row.get("captured_at"))
            if captured_at is None or captured_at > now or captured_at < now - timedelta(hours=24):
                continue
            history.append((captured_at, row.get("features", {})))
        history.append(
            (
                now,
                {
                    "mark_price": context.snapshot.mark_price or context.snapshot.last_price,
                    "oi": features.crypto_oi,
                    "aggressive_buy_volume": features.crypto_aggressive_buy_volume,
                    "aggressive_sell_volume": features.crypto_aggressive_sell_volume,
                    "top15_bid_quantity": features.crypto_top15_bid_quantity,
                    "top15_ask_quantity": features.crypto_top15_ask_quantity,
                },
            )
        )
        history.sort(key=lambda item: item[0])
        windows = {
            "1m": timedelta(minutes=1),
            "5m": timedelta(minutes=5),
            "15m": timedelta(minutes=15),
            "4h": timedelta(hours=4),
            "session": now - now.replace(hour=0, minute=0, second=0, microsecond=0),
        }
        return {
            timeframe: _aggregate_timeframe_market_rows(
                [item for item in history if item[0] >= now - duration],
                timeframe=timeframe,
            )
            for timeframe, duration in windows.items()
        }

    def _crypto_mark_history_features(self, symbol: str) -> dict[str, Any]:
        with self._lock:
            marks = list(self.crypto_mark_history.get(symbol, []))[-12:]
        if len(marks) < 3:
            return {"count": len(marks), "return_pct": None, "volatility_pct": None}
        returns = _returns(marks)
        return {
            "count": len(marks),
            "return_pct": round(((marks[-1] - marks[0]) / marks[0]) * 100, 6),
            "volatility_pct": round(_population_stddev(returns), 6),
        }

    def _crypto_candle_history_features(self, symbol: str) -> dict[str, Any]:
        candles = JsonlCryptoCandleStore(self.candle_file).read_symbol(symbol)
        candles.sort(key=lambda candle: candle.interval_start)
        contiguous = _latest_contiguous_candles(candles)
        latest = contiguous[-1] if contiguous else None
        latest_fields = {
            "latest_vwap": (
                float(latest.vwap)
                if latest is not None and float(latest.vwap or 0) != 0.0
                else None
            ),
            "latest_close": float(latest.close) if latest is not None else None,
            "latest_interval_start": (
                latest.interval_start.isoformat() if latest is not None else None
            ),
        }
        if len(contiguous) < 13:
            return {
                "count": len(contiguous),
                "return_pct": None,
                "volatility_pct": None,
            } | latest_fields
        closes = [candle.close for candle in contiguous[-13:]]
        return {
            "count": len(contiguous),
            "return_pct": round(((closes[-1] - closes[0]) / closes[0]) * 100, 6),
            "volatility_pct": round(_population_stddev(_returns(closes)), 6),
        } | latest_fields

    def _crypto_metric_history_features(self, symbol: str) -> dict[str, Any]:
        return crypto_metric_history_features(
            self._metric_rows_cached(),
            symbol,
        )

    def _refresh_rest_top15_depth(self, symbol: str) -> None:
        with self._lock:
            quote = self.quotes.get(symbol)
            if quote is None:
                return
            refreshed_at = float(quote.get("rest_top15_refreshed_at") or 0)
        if time.time() - refreshed_at < 5:
            return
        if self.rest_l2_fetcher is None and not self.socket_open:
            return
        try:
            payload = (
                self.rest_l2_fetcher(symbol)
                if self.rest_l2_fetcher is not None
                else self._fetch_delta_l2_orderbook(symbol)
            )
            result = payload.get("result", payload)
            bids = result.get("buy", [])
            asks = result.get("sell", [])
            bid_quantity = sum(_rest_level_quantity(level) for level in bids[:15])
            ask_quantity = sum(_rest_level_quantity(level) for level in asks[:15])
            total = bid_quantity + ask_quantity
            with self._lock:
                quote = self.quotes.setdefault(symbol, {"symbol": symbol})
                quote.update(
                    {
                        "top15_depth_available": bool(total),
                        "top15_bid_quantity": bid_quantity,
                        "top15_ask_quantity": ask_quantity,
                        "top15_depth_imbalance": (
                            (bid_quantity - ask_quantity) / total if total else None
                        ),
                        "top15_depth_source": "delta_rest_l2_top15",
                        "rest_top15_refreshed_at": time.time(),
                    }
                )
                quote.pop("rest_top15_error", None)
        except Exception as exc:
            with self._lock:
                self.quotes.setdefault(symbol, {"symbol": symbol})[
                    "rest_top15_error"
                ] = str(exc)

    @staticmethod
    def _fetch_delta_l2_orderbook(symbol: str) -> dict:
        request = Request(
            f"https://api.india.delta.exchange/v2/l2orderbook/{symbol}",
            headers={"User-Agent": "TradingAgentPaperValidation/1.0"},
        )
        with urlopen(request, timeout=2.0) as response:
            return json.loads(response.read().decode("utf-8"))

    def _crypto_btc_eth_correlation(self) -> float | None:
        with self._lock:
            btc = list(self.crypto_mark_history.get("BTCUSD", []))
            eth = list(self.crypto_mark_history.get("ETHUSD", []))
        count = min(len(btc), len(eth))
        if count < 3:
            return None
        btc_returns = _returns(btc[-count:])
        eth_returns = _returns(eth[-count:])
        btc_mean = sum(btc_returns) / len(btc_returns)
        eth_mean = sum(eth_returns) / len(eth_returns)
        numerator = sum(
            (btc_value - btc_mean) * (eth_value - eth_mean)
            for btc_value, eth_value in zip(btc_returns, eth_returns)
        )
        denominator = math.sqrt(
            sum((value - btc_mean) ** 2 for value in btc_returns)
            * sum((value - eth_mean) ** 2 for value in eth_returns)
        )
        return round(numerator / denominator, 6) if denominator else None

    def runner_status(self) -> dict[str, Any]:
        return self.runner_controller.status()

    def start_paper_runner(self) -> dict[str, Any]:
        return self.runner_controller.start()

    def stop_paper_runner(self) -> dict[str, Any]:
        return self.runner_controller.stop()

    def strategy_paper_status(self) -> dict[str, Any]:
        status = self.strategy_builder_service.paper_status(self.runner_controller.status())
        return status | self._strategy_paper_monitor(str(status.get("strategy_id") or ""))

    def start_strategy_paper_runner(self, body: dict[str, Any] | None = None) -> dict[str, Any]:
        return self.strategy_builder_service.paper_started(self.runner_controller.start())

    def stop_strategy_paper_runner(self, body: dict[str, Any] | None = None) -> dict[str, Any]:
        status = self.strategy_builder_service.paper_status(self.runner_controller.stop())
        return status | self._strategy_paper_monitor(str(status.get("strategy_id") or ""))

    def strategy_testnet_status(self) -> dict[str, Any]:
        return self.strategy_builder_service.testnet_status()

    def initialize_strategy_testnet(self, body: dict[str, Any]) -> dict[str, Any]:
        return self.strategy_builder_service.testnet_initialized(body)

    def _strategy_paper_monitor(self, strategy_id: str) -> dict[str, Any]:
        journal_rows = self._read_journal_rows_cached()
        scoped_rows = [row for row in journal_rows if _journal_strategy_id(row) == strategy_id]
        scoped_journal_ids = {str(row.get("journal_id")) for row in scoped_rows if row.get("journal_id")}
        positions = PaperPositionStore(self.positions_file).read_all()
        open_positions = [
            position
            for position in positions
            if position.get("status") == "open"
            and (
                not scoped_journal_ids
                or str(position.get("opened_from_journal_id")) in scoped_journal_ids
            )
        ]
        mtm = MarkToMarketEngine(_CachedDeltaPriceProvider(self)).mark_positions(open_positions)
        alerts = self.execution_alerts.read_all()
        return {
            "monitor": {
                "latest_decisions": list(reversed(scoped_rows[-10:])),
                "latest_accepted_decision": next(
                    (
                        row
                        for row in reversed(scoped_rows)
                        if row.get("approved") or row.get("status") == "PAPER_ORDER_CREATED"
                    ),
                    None,
                ),
                "accepted_decisions": sum(
                    1
                    for row in scoped_rows
                    if row.get("approved") or row.get("status") == "PAPER_ORDER_CREATED"
                ),
                "rejected_decisions": sum(
                    1
                    for row in scoped_rows
                    if row.get("approved") is False or row.get("status") == "REJECTED"
                ),
                "open_positions": open_positions,
                "mtm": asdict(mtm),
                "marked_positions": asdict(mtm)["positions"],
                "pnl_attribution": summarize_pnl_attribution(scoped_rows, positions),
                "reconciliation": self.reconciliation_reports.load(),
                "alerts": alerts[-5:],
                "report_links": {
                    "validation": "/strategy-builder/validation",
                    "paper": "/strategy-builder/paper",
                    "testnet": "/strategy-builder/testnet",
                },
            }
        }

    def close(self) -> None:
        self._stopped.set()
        if self.external_derivatives_context is not None:
            self.external_derivatives_context.close()
        socket = self._socket
        if socket is not None:
            socket.close()

    def on_open(self, socket) -> None:
        socket.send(json.dumps(self.subscription_payload()))
        with self._lock:
            self.socket_open = True
            self.last_connected_at = datetime.now().isoformat()
            self.last_error = None

    def on_message(self, socket, raw_message: str) -> None:
        message = json.loads(raw_message)
        if message.get("type") == "system_status":
            with self._lock:
                self.exchange_status = str(message.get("status") or "unknown")
                self.exchange_event = str(message.get("event") or "status_update")
            return
        symbol = str(message.get("sy") or message.get("symbol") or "")
        if symbol not in self.SYMBOLS:
            return
        received_at = datetime.now().isoformat()
        with self._lock:
            quote = self.quotes.setdefault(symbol, {"symbol": symbol})
            quote["received_at"] = received_at
            quote["timestamp"] = message.get("ts") or received_at
            if message.get("type") == "ticker":
                contract = _compact_contract(message, symbol)
                ohlc = contract.get("ohlc") if isinstance(contract.get("ohlc"), list) else []
                quotes = contract.get("q") if isinstance(contract.get("q"), list) else []
                _merge_present(
                    quote,
                    {
                        "mark_price": contract.get("m"),
                        "spot_price": message.get("sp"),
                        "open": _at(ohlc, 0),
                        "high": _at(ohlc, 1),
                        "low": _at(ohlc, 2),
                        "close": _at(ohlc, 3),
                        "oi": _first(contract.get("oi")),
                        "turnover": _first(contract.get("to")),
                        "best_ask": _at(quotes, 0),
                        "ask_quantity": _at(quotes, 1),
                        "best_bid": _at(quotes, 2),
                        "bid_quantity": _at(quotes, 3),
                    },
                )
                mark_price = _float_value(quote.get("mark_price"))
                if mark_price is not None:
                    history = self.crypto_mark_history.setdefault(symbol, [])
                    history.append(mark_price)
                    del history[:-120]
            elif message.get("type") == "ob_l1":
                _merge_present(
                    quote,
                    {
                        "best_ask": message.get("ap"),
                        "ask_quantity": message.get("as"),
                        "best_bid": message.get("bp"),
                        "bid_quantity": message.get("bs"),
                    },
                )
            elif message.get("type") == "funding_rate":
                _merge_present(quote, {"funding_rate": message.get("fr")})
            elif message.get("type") == "ob_l2":
                bids = message.get("b") if isinstance(message.get("b"), list) else []
                asks = message.get("a") if isinstance(message.get("a"), list) else []
                bid_quantity = sum(_level_quantity(level) for level in bids[:15])
                ask_quantity = sum(_level_quantity(level) for level in asks[:15])
                total = bid_quantity + ask_quantity
                _merge_present(
                    quote,
                    {
                        "top15_depth_available": bool(total),
                        "top15_bid_quantity": bid_quantity,
                        "top15_ask_quantity": ask_quantity,
                        "top15_depth_imbalance": (
                            (bid_quantity - ask_quantity) / total if total else None
                        ),
                        "top15_depth_source": "delta_websocket_ob_l2",
                    },
                )
            elif message.get("type") == "trades":
                size = _float_value(message.get("s"), 0.0) or 0.0
                buyer_is_taker = message.get("r") == "t"
                now = self.clock()
                events = self.trade_flow_events.setdefault(symbol, [])
                events.append((now, size, buyer_is_taker))
                cutoff = now - self.trade_flow_window_seconds
                events[:] = [event for event in events if event[0] >= cutoff]
                buy = sum(event[1] for event in events if event[2])
                sell = sum(event[1] for event in events if not event[2])
                total = buy + sell
                quote["aggressive_buy_volume"] = buy
                quote["aggressive_sell_volume"] = sell
                quote["trade_flow_available"] = bool(total)
                quote["trade_flow_imbalance"] = (
                    (buy - sell) / total if total else None
                )
                quote["trade_flow_window_seconds"] = self.trade_flow_window_seconds

    def on_error(self, socket, error) -> None:
        with self._lock:
            self.last_error = str(error)

    def on_close(self, socket, status_code, message) -> None:
        with self._lock:
            self.socket_open = False

    def subscription_payload(self) -> dict[str, Any]:
        return self.public_ws_config.subscribe_payload(
            self.PUBLIC_CHANNELS,
            self.SYMBOLS,
            symbolless_channels=self.PUBLIC_SYMBOLLESS_CHANNELS,
        )

    def _run_forever(self) -> None:
        while not self._stopped.is_set():
            try:
                socket = self.websocket_factory(
                    self.WEBSOCKET_URL,
                    on_open=self.on_open,
                    on_message=self.on_message,
                    on_error=self.on_error,
                    on_close=self.on_close,
                )
                self._socket = socket
                socket.run_forever()
            except Exception as exc:
                self.on_error(None, exc)
            finally:
                with self._lock:
                    self.socket_open = False
            if self._stopped.wait(self.reconnect_delay_seconds):
                return

    @staticmethod
    def _default_websocket_factory(*args, **kwargs):
        import websocket

        return websocket.WebSocketApp(*args, **kwargs)


class DeltaStreamHTTPServer(ThreadingHTTPServer):
    def __init__(self, server_address, manager: DeltaStreamManager):
        super().__init__(server_address, DeltaStreamRequestHandler)
        self.manager = manager


class DeltaStreamRequestHandler(BaseHTTPRequestHandler):
    server: DeltaStreamHTTPServer

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        if path == "/health":
            self._write_json(200, self.server.manager.health())
            return
        if path == "/quotes":
            self._write_json(200, self.server.manager.cached_quotes())
            return
        if path == "/dashboard":
            self._write_json(200, self.server.manager.dashboard())
            return
        if path == "/runner":
            self._write_json(200, self.server.manager.runner_status())
            return
        if path == "/strategy-profile":
            self._write_json(200, self.server.manager.get_strategy_profile())
            return
        if path == "/live-guard":
            self._write_json(200, self.server.manager.get_live_guard_status())
            return
        if handle_strategy_builder_get(self, parsed):
            return
        self._write_json(404, {"error": "not_found"})

    def do_POST(self) -> None:
        if not self._mutation_authorized():
            return
        path = urlparse(self.path).path
        if path == "/paper-position/close":
            try:
                body = self._read_json()
                self._write_json(
                    200,
                    self.server.manager.close_paper_position(
                        str(body.get("position_id", ""))
                    ),
                )
            except Exception as exc:
                self._write_json(400, {"error": str(exc)})
            return
        if path == "/paper-trades/clear":
            try:
                self._read_json()
                self._write_json(200, self.server.manager.clear_paper_trades())
            except Exception as exc:
                self._write_json(400, {"error": str(exc)})
            return
        if path == "/runner/start":
            self._write_json(200, self.server.manager.start_paper_runner())
            return
        if path == "/runner/stop":
            self._write_json(200, self.server.manager.stop_paper_runner())
            return
        if path == "/strategy-profile":
            try:
                body = self._read_json()
                self._write_json(200, self.server.manager.update_strategy_profile(body))
            except Exception as exc:
                self._write_json(400, {"error": str(exc)})
            return
        if handle_strategy_builder_post(self, path):
            return
        if path == "/decision-report/refresh":
            try:
                body = self._read_json()
                self._write_json(200, self.server.manager.refresh_crypto_decision_report(body))
            except Exception as exc:
                self._write_json(400, {"error": str(exc)})
            return
        if path == "/live-guard/kill-switch":
            try:
                body = self._read_json()
                self._write_json(200, self.server.manager.update_live_kill_switch(body))
            except Exception as exc:
                self._write_json(400, {"error": str(exc)})
            return
        if path == "/live-guard/operator-approval":
            try:
                body = self._read_json()
                self._write_json(200, self.server.manager.update_operator_approval(body))
            except Exception as exc:
                self._write_json(400, {"error": str(exc)})
            return
        if path == "/live-guard/heartbeat":
            try:
                self._read_json()
                self._write_json(200, self.server.manager.run_live_guard_heartbeat())
            except Exception as exc:
                self._write_json(400, {"error": str(exc)})
            return
        if path == "/shutdown":
            self._write_json(200, {"status": "shutting_down"})
            self.server.manager.close()
            Thread(target=self.server.shutdown, daemon=True).start()
            return
        self._write_json(404, {"error": "not_found"})

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        max_bytes = int(os.getenv("TRADING_API_MAX_REQUEST_BYTES", str(1024 * 1024)))
        if length < 0 or length > max_bytes:
            raise ValueError(f"Request body exceeds {max_bytes} bytes.")
        if not length:
            return {}
        return json.loads(self.rfile.read(length).decode("utf-8"))

    @staticmethod
    def _allowed_ui_origins() -> set[str]:
        configured = os.getenv("TRADING_UI_ORIGINS", "").strip()
        if configured:
            return {origin.strip().rstrip("/") for origin in configured.split(",") if origin.strip()}
        return {
            "http://127.0.0.1:4173",
            "http://localhost:4173",
            "http://127.0.0.1:5173",
            "http://localhost:5173",
            "http://127.0.0.1:5174",
            "http://localhost:5174",
        }

    def _origin_allowed(self) -> bool:
        origin = str(self.headers.get("Origin") or "").rstrip("/")
        return not origin or origin in self._allowed_ui_origins()

    def _mutation_authorized(self) -> bool:
        if not self._origin_allowed():
            self._write_json(403, {"error": "origin_not_allowed"})
            return False
        expected = os.getenv("TRADING_API_TOKEN", "").strip()
        if expected:
            supplied = str(self.headers.get("X-Trading-Project-Token") or "")
            if not supplied or not hmac.compare_digest(supplied, expected):
                self._write_json(401, {"error": "authentication_required"})
                return False
        return True

    def do_OPTIONS(self) -> None:
        if not self._origin_allowed():
            self.send_response(403)
            self.end_headers()
            return
        self.send_response(204)
        self._write_cors_headers()
        self.end_headers()

    def log_message(self, format: str, *args) -> None:
        return

    def _write_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self._write_cors_headers()
        self.end_headers()
        self.wfile.write(body)

    def _write_cors_headers(self) -> None:
        origin = str(self.headers.get("Origin") or "").rstrip("/")
        if origin in self._allowed_ui_origins():
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Trading-Project-Token")


def serve(host: str = "127.0.0.1", port: int = 8766) -> None:
    if host not in {"127.0.0.1", "localhost"} and not _env_bool("ALLOW_REMOTE_TRADING_API"):
        raise ValueError("Trading API must bind to localhost unless ALLOW_REMOTE_TRADING_API=true.")
    manager = DeltaStreamManager(
        external_derivatives_context=BybitDerivativesContext()
    )
    manager.start()
    DeltaStreamHTTPServer((host, port), manager).serve_forever()


def _compact_contract(message: dict, symbol: str) -> dict:
    contracts = message.get("d")
    if not isinstance(contracts, list):
        return {}
    for contract in contracts:
        if isinstance(contract, dict) and contract.get("s") == symbol:
            return contract
    return {}


def _first(value):
    return value[0] if isinstance(value, list) and value else value


def _at(values: list, index: int):
    return values[index] if len(values) > index else None


def _merge_present(target: dict, updates: dict) -> None:
    target.update({key: value for key, value in updates.items() if value is not None})


def _crypto_context_from_cached_quote(
    symbol: str,
    quote: dict[str, Any],
    *,
    peer_correlation: float | None = None,
    mark_history: dict[str, Any] | None = None,
    candle_history: dict[str, Any] | None = None,
    metric_history: dict[str, Any] | None = None,
    external_context: dict[str, Any] | None = None,
) -> MarketContext:
    last_price = _float_value(quote.get("mark_price") or quote.get("spot_price"))
    if last_price is None:
        raise ValueError(f"No cached Delta mark price for {symbol}.")
    mark_history = mark_history or {}
    candle_history = candle_history or {}
    metric_history = metric_history or {}
    external_context = external_context or {}
    return MarketContext(
        snapshot=MarketSnapshot(
            symbol=symbol,
            timestamp=_datetime_value(quote.get("timestamp") or quote.get("received_at")),
            last_price=last_price,
            open=_float_value(quote.get("open"), last_price),
            high=_float_value(quote.get("high"), last_price),
            low=_float_value(quote.get("low"), last_price),
            close=_float_value(quote.get("close"), last_price),
            volume=_int_value(quote.get("volume")),
            vwap=(
                _float_value(candle_history.get("latest_vwap"))
                or _float_value(quote.get("vwap"))
                or _float_value(quote.get("close"))
                or last_price
            ),
            oi=_int_value(quote.get("oi")),
            regime_hint="delta_crypto_stream",
            mark_price=_float_value(quote.get("mark_price"), last_price),
            spot_price=_float_value(quote.get("spot_price")),
            funding_rate=_float_value(quote.get("funding_rate")),
            best_bid=_float_value(quote.get("best_bid")),
            best_ask=_float_value(quote.get("best_ask")),
            bid_quantity=_int_value(quote.get("bid_quantity")),
            ask_quantity=_int_value(quote.get("ask_quantity")),
            turnover=_float_value(quote.get("turnover")),
            peer_correlation=peer_correlation,
            crypto_mark_history_count=int(mark_history.get("count") or 0),
            crypto_bounded_return_pct=mark_history.get("return_pct"),
            crypto_bounded_volatility_pct=mark_history.get("volatility_pct"),
            crypto_candle_history_count=int(candle_history.get("count") or 0),
            crypto_candle_return_pct=candle_history.get("return_pct"),
            crypto_candle_volatility_pct=candle_history.get("volatility_pct"),
            crypto_top15_depth_available=bool(quote.get("top15_depth_available")),
            crypto_top15_depth_imbalance=_float_value(quote.get("top15_depth_imbalance")),
            crypto_top15_bid_quantity=_float_value(quote.get("top15_bid_quantity"), 0.0) or 0.0,
            crypto_top15_ask_quantity=_float_value(quote.get("top15_ask_quantity"), 0.0) or 0.0,
            crypto_trade_flow_available=bool(quote.get("trade_flow_available")),
            crypto_aggressive_buy_volume=_float_value(quote.get("aggressive_buy_volume"), 0.0) or 0.0,
            crypto_aggressive_sell_volume=_float_value(quote.get("aggressive_sell_volume"), 0.0) or 0.0,
            crypto_trade_flow_imbalance=_float_value(quote.get("trade_flow_imbalance")),
            crypto_trade_flow_window_seconds=int(
                quote.get("trade_flow_window_seconds") or 0
            ),
            crypto_funding_history_count=int(metric_history.get("funding_history_count") or 0),
            crypto_funding_percentile=metric_history.get("funding_percentile"),
            crypto_oi_history_count=int(metric_history.get("oi_history_count") or 0),
            crypto_oi_percentile=metric_history.get("oi_percentile"),
            crypto_exchange_status=quote.get("exchange_status"),
            crypto_exchange_event=quote.get("exchange_event"),
            crypto_long_account_ratio=_float_value(external_context.get("long_account_ratio")),
            crypto_short_account_ratio=_float_value(external_context.get("short_account_ratio")),
            crypto_long_liquidation_notional=_float_value(
                external_context.get("long_liquidation_notional")
            ),
            crypto_short_liquidation_notional=_float_value(
                external_context.get("short_liquidation_notional")
            ),
            crypto_liquidation_window_seconds=int(
                external_context.get("liquidation_window_seconds") or 0
            ),
        )
    )


def _datetime_value(value) -> datetime:
    if value is None:
        return datetime.now()
    try:
        return datetime.fromisoformat(str(value))
    except ValueError:
        timestamp = int(value)
        if timestamp > 100_000_000_000_000:
            timestamp /= 1_000_000
        elif timestamp > 100_000_000_000:
            timestamp /= 1_000
        return datetime.fromtimestamp(timestamp)


def _float_value(value, default=None) -> float | None:
    return float(value) if value is not None else default


def _int_value(value, default: int = 0) -> int:
    return int(float(value)) if value is not None else default


def _journal_strategy_id(row: dict[str, Any]) -> str | None:
    direct = row.get("strategy_id") or row.get("strategy_builder_id")
    if direct:
        return str(direct)
    evidence = row.get("decision_evidence") if isinstance(row.get("decision_evidence"), dict) else {}
    builder = evidence.get("strategy_builder") if isinstance(evidence.get("strategy_builder"), dict) else {}
    definition = builder.get("definition") if isinstance(builder.get("definition"), dict) else {}
    return str(definition.get("id")) if definition.get("id") else None


def _returns(values: list[float]) -> list[float]:
    return [
        ((current - previous) / previous) * 100
        for previous, current in zip(values, values[1:])
        if previous
    ]


def _population_stddev(values: list[float]) -> float:
    if not values:
        return 0.0
    mean = sum(values) / len(values)
    return math.sqrt(sum((value - mean) ** 2 for value in values) / len(values))


def _latest_contiguous_candles(candles: list) -> list:
    if not candles:
        return []
    contiguous = [candles[-1]]
    for candle in reversed(candles[:-1]):
        latest = contiguous[-1]
        expected_seconds = latest.interval_seconds
        gap_seconds = (latest.interval_start - candle.interval_start).total_seconds()
        if candle.interval_seconds != expected_seconds or gap_seconds != expected_seconds:
            break
        contiguous.append(candle)
    contiguous.reverse()
    return contiguous


def _level_quantity(level) -> float:
    if isinstance(level, (list, tuple)) and len(level) > 1:
        return float(level[1])
    if isinstance(level, dict):
        return float(level.get("size") or level.get("quantity") or 0)
    return 0.0


def _rest_level_quantity(level) -> float:
    if isinstance(level, dict):
        return float(level.get("size") or level.get("quantity") or 0)
    return _level_quantity(level)


def _summarize_crypto_exposure(
    open_positions: list[dict],
    marked_positions: list[dict],
    *,
    stop_loss: float,
) -> list[dict[str, Any]]:
    marks = {
        str(position.get("position_id")): position
        for position in marked_positions
    }
    grouped: dict[tuple[str, str], dict[str, Any]] = {}
    for position in open_positions:
        position_id = str(position.get("position_id", "UNKNOWN"))
        mark = marks.get(position_id, {})
        position_size = float(position.get("position_size") or 1.0)
        for index, leg in enumerate(position.get("legs", [])):
            symbol = str(leg.get("symbol") or position.get("symbol") or "UNKNOWN")
            side = str(leg.get("side") or "").upper()
            quantity = float(leg.get("quantity") or 0) * position_size
            entry_price = float(
                leg.get("entry_price")
                or (position.get("entry_prices") or {}).get(symbol)
                or 0
            )
            marked_legs = mark.get("legs") or []
            marked_leg = marked_legs[index] if index < len(marked_legs) else {}
            key = (symbol, side)
            summary = grouped.setdefault(
                key,
                {
                    "symbol": symbol,
                    "side": side,
                    "entry_count": 0,
                    "total_quantity": 0.0,
                    "weighted_entry_total": 0.0,
                    "latest_price": None,
                    "unrealized_pnl": 0.0,
                    "planned_risk": 0.0,
                    "position_ids": [],
                },
            )
            summary["entry_count"] += 1
            summary["total_quantity"] += quantity
            summary["weighted_entry_total"] += entry_price * quantity
            if marked_leg.get("last_price") is not None:
                summary["latest_price"] = float(marked_leg["last_price"])
            summary["unrealized_pnl"] += float(
                marked_leg.get("unrealized_pnl") or 0
            )
            summary["planned_risk"] += abs(stop_loss)
            summary["position_ids"].append(position_id)

    result = []
    for summary in grouped.values():
        quantity = summary.pop("total_quantity")
        weighted_total = summary.pop("weighted_entry_total")
        result.append(
            summary
            | {
                "total_quantity": round(quantity, 8),
                "weighted_average_entry": (
                    round(weighted_total / quantity, 8) if quantity else None
                ),
                "unrealized_pnl": round(summary["unrealized_pnl"], 2),
                "planned_risk": round(summary["planned_risk"], 2),
            }
        )
    return sorted(result, key=lambda row: (row["symbol"], row["side"]))


class _CachedDeltaPriceProvider:
    def __init__(self, manager: DeltaStreamManager) -> None:
        self.manager = manager

    def get_latest_context(self, symbol: str):
        quote = self.manager.cached_quotes().get(symbol)
        if quote is None:
            raise ValueError(f"No cached Delta quote for {symbol}.")
        last_price = quote.get("mark_price") or quote.get("spot_price")
        if last_price is None:
            raise ValueError(f"No cached Delta mark price for {symbol}.")
        return SimpleNamespace(snapshot=SimpleNamespace(last_price=float(last_price)))


class DeltaPaperRunnerController:
    def __init__(
        self,
        root: Path | None = None,
        *,
        python_executable: str | None = None,
    ) -> None:
        self.root = root or Path(__file__).resolve().parents[1]
        self.python_executable = python_executable or sys.executable
        self.pid_file = self.root / "data" / "delta_paper_runner.pid"
        self.stdout_file = self.root / "data" / "delta_paper_runner.log"
        self.stderr_file = self.root / "data" / "delta_paper_runner.error.log"

    def status(self) -> dict[str, Any]:
        pid = self._read_pid()
        active = pid is not None and _process_exists(pid)
        if pid is not None and not active:
            self.pid_file.unlink(missing_ok=True)
            pid = None
        return {
            "active": active,
            "pid": pid,
            "mode": "paper_only",
            "apply_exits": True,
        }

    def start(self) -> dict[str, Any]:
        status = self.status()
        if status["active"]:
            return status | {"message": "Delta paper runner is already active."}

        self.pid_file.parent.mkdir(parents=True, exist_ok=True)
        with self.stdout_file.open("ab") as stdout, self.stderr_file.open("ab") as stderr:
            process = subprocess.Popen(
                [
                    self.python_executable,
                    "tools/delta_continuous_paper.py",
                    "--apply-exits",
                ],
                cwd=self.root,
                stdout=stdout,
                stderr=stderr,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        self.pid_file.write_text(str(process.pid), encoding="ascii")
        return self.status() | {"message": "Delta paper runner started."}

    def stop(self) -> dict[str, Any]:
        status = self.status()
        if not status["active"]:
            return status | {"message": "Delta paper runner is already stopped."}

        os.kill(int(status["pid"]), signal.SIGTERM)
        self.pid_file.unlink(missing_ok=True)
        return self.status() | {"message": "Delta paper runner stopped."}

    def _read_pid(self) -> int | None:
        if not self.pid_file.exists():
            return None
        try:
            return int(self.pid_file.read_text(encoding="ascii").strip())
        except ValueError:
            self.pid_file.unlink(missing_ok=True)
            return None


def _observation_datetime(value: object) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def _aggregate_timeframe_market_rows(
    rows: list[tuple[datetime, dict[str, Any]]],
    *,
    timeframe: str,
) -> TimeframeMarketFeatures:
    if not rows:
        return TimeframeMarketFeatures()
    rows = sorted(rows, key=lambda item: item[0])
    prices = [
        float(value)
        for _, values in rows
        if (value := values.get("mark_price")) is not None and float(value) > 0
    ]
    oi_values = [
        int(float(value))
        for _, values in rows
        if (value := values.get("oi")) is not None
    ]

    if timeframe in {"1m", "5m"}:
        flow_rows = rows[-1:]
    else:
        bucketed: dict[int, tuple[datetime, dict[str, Any]]] = {}
        for captured_at, values in rows:
            bucketed[int(captured_at.timestamp()) // 300] = (captured_at, values)
        flow_rows = [bucketed[key] for key in sorted(bucketed)]
    aggressive_buy = sum(
        float(values.get("aggressive_buy_volume") or 0.0)
        for _, values in flow_rows
    )
    aggressive_sell = sum(
        float(values.get("aggressive_sell_volume") or 0.0)
        for _, values in flow_rows
    )
    flow_total = aggressive_buy + aggressive_sell

    bid_values = [
        float(value)
        for _, values in rows
        if (value := values.get("top15_bid_quantity")) is not None and float(value) > 0
    ]
    ask_values = [
        float(value)
        for _, values in rows
        if (value := values.get("top15_ask_quantity")) is not None and float(value) > 0
    ]
    bid_depth = sum(bid_values) / len(bid_values) if bid_values else 0.0
    ask_depth = sum(ask_values) / len(ask_values) if ask_values else 0.0
    depth_total = bid_depth + ask_depth

    returns = _returns(prices) if len(prices) >= 2 else []
    price_changes = [abs(prices[index] - prices[index - 1]) for index in range(1, len(prices))]
    close = prices[-1] if prices else None
    high = max(prices) if prices else None
    low = min(prices) if prices else None
    return TimeframeMarketFeatures(
        history_count=len(rows),
        price=close,
        high=high,
        low=low,
        close=close,
        realized_volatility_pct=(
            _population_stddev(returns) if returns else 0.0
        ),
        atr=(sum(price_changes) / len(price_changes) if price_changes else 0.0),
        candle_volatility_pct=(
            ((high - low) / close) * 100.0
            if high is not None and low is not None and close
            else 0.0
        ),
        aggressive_buy_volume=aggressive_buy,
        aggressive_sell_volume=aggressive_sell,
        trade_flow_imbalance=(
            (aggressive_buy - aggressive_sell) / flow_total
            if flow_total > 0
            else None
        ),
        oi_current=oi_values[-1] if oi_values else None,
        oi_previous=oi_values[0] if len(oi_values) >= 2 else None,
        oi_change=(oi_values[-1] - oi_values[0] if len(oi_values) >= 2 else None),
        bid_depth=bid_depth,
        ask_depth=ask_depth,
        depth_imbalance=(
            (bid_depth - ask_depth) / depth_total
            if depth_total > 0
            else None
        ),
    )


def _process_exists(pid: int) -> bool:
    if os.name == "nt":
        import ctypes

        process_query_limited_information = 0x1000
        handle = ctypes.windll.kernel32.OpenProcess(
            process_query_limited_information,
            False,
            pid,
        )
        if not handle:
            return False
        ctypes.windll.kernel32.CloseHandle(handle)
        return True
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def _file_cache_key(path: Path) -> tuple[int, int] | None:
    if not path.exists():
        return None
    stat = path.stat()
    return stat.st_mtime_ns, stat.st_size


def _read_json_file(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}


if __name__ == "__main__":
    serve()

