from __future__ import annotations

from copy import deepcopy
from itertools import product
from typing import Any, Callable

from trading_ai.crypto_candle_capture import JsonlCryptoCandleStore
from trading_ai.strategy_builder.backtester import (
    chronological_split,
    frames_from_candles,
    run_backtest,
    run_walk_forward,
)
from trading_ai.strategy_builder.promotion_gate import evaluate_promotion_gate
from trading_ai.strategy_builder.rule_engine import preview_strategy
from trading_ai.strategy_builder.schema import RULE_OPERATORS
from trading_ai.strategy_builder.schema_v2 import GROUP_STAGE_ORDER_V2, SCHEMA_VERSION_V2, strategy_definition_v2_json_schema
from trading_ai.strategy_builder.schema_v2 import migrate_v1_to_v2
from trading_ai.strategy_builder.service import strategy_builder_rule_values
from trading_ai.strategy_builder.templates import apply_strategy_template, strategy_templates


class StrategyBuilderRuntimeService:
    def __init__(
        self,
        *,
        strategy_profiles: Any,
        strategy_builder: Any,
        indicator_registry: Any,
        validation_reports: Any,
        forward_paper_tracker: Any,
        testnet_validation: Any,
        candle_file: str,
        intelligence_provider: Callable[[], dict[str, Any]],
    ) -> None:
        self.strategy_profiles = strategy_profiles
        self.strategy_builder = strategy_builder
        self.indicator_registry = indicator_registry
        self.validation_reports = validation_reports
        self.forward_paper_tracker = forward_paper_tracker
        self.testnet_validation = testnet_validation
        self.candle_file = candle_file
        self.intelligence_provider = intelligence_provider

    def get_active(self) -> dict[str, Any]:
        payload = self.strategy_profiles.load()
        return self.strategy_builder.active("crypto", payload)

    def list_definitions(self) -> dict[str, Any]:
        payload = self.strategy_profiles.load()
        return {"strategies": self.strategy_builder.list_definitions(payload)}

    def indicators(self) -> dict[str, Any]:
        return {
            "indicators": self.indicator_registry.definitions(),
            "timeframes": ["1m", "3m", "5m", "15m", "30m", "1h", "4h", "1d"],
        }

    def schema_metadata(self) -> dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION_V2,
            "timeframes": self.indicators()["timeframes"],
            "group_stages": list(GROUP_STAGE_ORDER_V2),
            "group_operators": ["ALL", "ANY", "NOT", "WEIGHTED"],
            "rule_operators": sorted(RULE_OPERATORS),
            "rule_types": [
                "indicator_condition",
                "market_condition",
                "risk",
                "execution",
            ],
            "indicators": self.indicator_registry.definitions(),
            "deployment_modes": ["paper", "testnet", "live_locked"],
            "templates": strategy_templates(),
            "json_schema": strategy_definition_v2_json_schema(),
        }

    def templates(self) -> dict[str, Any]:
        return {"templates": strategy_templates()}

    def template_draft(self, body: dict[str, Any]) -> dict[str, Any]:
        source = body.get("strategy") or self.get_active()
        return apply_strategy_template(source, str(body.get("template_id") or "trend_pullback"))

    def update(self, body: dict[str, Any]) -> dict[str, Any]:
        definition = body.get("strategy") if "strategy" in body else body
        payload = self.strategy_profiles.load()
        saved = self.strategy_builder.upsert(
            definition,
            activate_for_market=bool(body.get("activate", True)),
            profile_payload=payload,
        )
        return saved["strategies"][str(definition["id"])]

    def clone(self, body: dict[str, Any]) -> dict[str, Any]:
        return self.strategy_builder.clone(
            str(body.get("source_id") or self.get_active()["id"]),
            str(body.get("new_id") or ""),
            name=str(body.get("name") or "") or None,
            profile_payload=self.strategy_profiles.load(),
        )

    def archive(self, body: dict[str, Any]) -> dict[str, Any]:
        return self.strategy_builder.archive(
            str(body.get("strategy_id") or ""),
            profile_payload=self.strategy_profiles.load(),
        )

    def migrate_v2(self, body: dict[str, Any]) -> dict[str, Any]:
        payload = self.strategy_profiles.load()
        source = body.get("strategy") or self.get_active()
        if source.get("schema_version") != "strategy_builder.v1":
            raise ValueError("Only strategy_builder.v1 strategies can be migrated to v2 drafts.")
        migrated = migrate_v1_to_v2(source)
        migrated["id"] = str(body.get("new_id") or f"{source['id']}_v2")
        migrated["name"] = str(body.get("name") or f"{source.get('name') or source['id']} V2")
        migrated["status"] = "draft"
        saved = self.strategy_builder.upsert(
            migrated,
            activate_for_market=bool(body.get("activate", False)),
            profile_payload=payload,
        )
        return saved["strategies"][migrated["id"]]

    def preview(self, body: dict[str, Any]) -> dict[str, Any]:
        definition = body.get("strategy") or self.get_active()
        symbol = str(body.get("symbol") or "BTCUSD")
        intelligence = self.intelligence_provider().get(symbol, {})
        profile_score = intelligence.get("strategy_profile_score") or {}
        rule_values = body.get("rule_values") or strategy_builder_rule_values(
            definition,
            intelligence,
            profile_score,
        )
        return preview_strategy(definition, rule_values=rule_values)

    def replay(self, body: dict[str, Any]) -> dict[str, Any]:
        definition = body.get("strategy") or self.get_active()
        frames = self._frames_from_body(body, definition)
        if not frames:
            raise ValueError("Replay requires at least one chronological evidence frame.")
        index = max(0, min(int(body.get("index", len(frames) - 1)), len(frames) - 1))
        limit = max(1, min(int(body.get("limit", 120)), 500))
        selected = frames[index]
        preview = preview_strategy(definition, rule_values=selected.get("rule_values") or {})
        timeline_start = max(0, index - limit + 1)
        timeline_frames = frames[timeline_start:index + 1]
        timeline = []
        for row_index, frame in enumerate(timeline_frames):
            frame_preview = preview_strategy(definition, rule_values=frame.get("rule_values") or {})
            timeline.append({
                "index": timeline_start + row_index,
                "timestamp": frame.get("timestamp"),
                "price": frame.get("price"),
                "passed": frame_preview.get("passed"),
                "decision": frame_preview.get("decision"),
                "direction": frame_preview.get("direction"),
                "score": frame_preview.get("strategy_score"),
                "failed_rules": len(frame_preview.get("explainability", {}).get("failed_rules") or []),
            })
        return {
            "strategy_id": definition["id"],
            "symbol": str(body.get("symbol") or "BTCUSD"),
            "frame_count": len(frames),
            "index": index,
            "frame": selected,
            "preview": preview,
            "timeline": timeline,
        }

    def compare(self, body: dict[str, Any]) -> dict[str, Any]:
        definition = body.get("strategy") or self.get_active()
        frames = self._frames_from_body(body, definition)
        if len(frames) < 2:
            raise ValueError("Parameter compare requires at least two chronological evidence frames.")
        grid = body.get("grid") or {
            "minimum_score": [50, 60, 70],
            "fill_mode": ["next_open", "worst"],
        }
        keys = [str(key) for key in grid.keys()]
        values = [list(grid[key]) for key in keys]
        combinations = list(product(*values))
        if len(combinations) > 36:
            raise ValueError("Parameter compare grid is limited to 36 variants.")
        rows = []
        for values_row in combinations:
            parameters = dict(zip(keys, values_row))
            variant = _strategy_variant(definition, parameters)
            report = run_backtest(
                variant,
                frames,
                fee_bps=float(body.get("fee_bps", 5.0)),
                slippage_bps=float(body.get("slippage_bps", 2.0)),
                funding_bps=float(body.get("funding_bps", 0.0)),
                fill_mode=str(parameters.get("fill_mode") or body.get("fill_mode") or "next_open"),
            )
            rows.append({
                "parameters": parameters,
                "metrics": report["metrics"],
                "distribution": report["distribution"],
                "assumptions": report["assumptions"],
            })
        rows.sort(key=lambda row: (row["metrics"]["net_pnl"], row["metrics"]["expectancy"]), reverse=True)
        for index, row in enumerate(rows, start=1):
            row["rank"] = index
        return {
            "strategy_id": definition["id"],
            "frame_count": len(frames),
            "variant_count": len(rows),
            "rows": rows,
        }

    def backtest(self, body: dict[str, Any]) -> dict[str, Any]:
        definition = body.get("strategy") or self.get_active()
        frames = self._frames_from_body(body, definition)
        if len(frames) < 2:
            raise ValueError("Backtest requires at least two chronological evidence frames.")
        fee_bps = float(body.get("fee_bps", 5.0))
        slippage_bps = float(body.get("slippage_bps", 2.0))
        funding_bps = float(body.get("funding_bps", 0.0))
        fill_mode = str(body.get("fill_mode") or "next_open")
        training, out_of_sample_frames = chronological_split(
            frames,
            out_of_sample_fraction=float(body.get("out_of_sample_fraction", 0.25)),
        )
        historical = run_backtest(definition, training, fee_bps=fee_bps, slippage_bps=slippage_bps, funding_bps=funding_bps, fill_mode=fill_mode)
        out_of_sample = run_backtest(
            definition,
            out_of_sample_frames,
            fee_bps=fee_bps,
            slippage_bps=slippage_bps,
            funding_bps=funding_bps,
            fill_mode=fill_mode,
        )
        walk_forward = run_walk_forward(
            definition,
            frames,
            window_size=max(2, int(body.get("walk_forward_window", max(2, len(frames) // 4)))),
            fee_bps=fee_bps,
            slippage_bps=slippage_bps,
            funding_bps=funding_bps,
            fill_mode=fill_mode,
        )
        forward_paper = self.forward_paper_tracker.report()
        promotion = evaluate_promotion_gate(
            historical,
            out_of_sample,
            walk_forward,
            forward_paper_days=int(body.get("forward_paper_days", forward_paper.get("duration_days", 0))),
            reconciliation_errors=int(body.get("reconciliation_errors", forward_paper.get("reconciliation_errors", 0))),
            unhandled_exceptions=int(body.get("unhandled_exceptions", forward_paper.get("unhandled_exceptions", 0))),
            testnet_execution_passed=bool(self.testnet_validation.report().get("passed", False)),
            operator_approved=False,
            thresholds=body.get("thresholds"),
        )
        report = {
            "historical": historical,
            "out_of_sample": out_of_sample,
            "walk_forward": walk_forward,
            "promotion_gate": promotion,
            "forward_paper": forward_paper,
        }
        report["quality_checklist"] = _quality_checklist(
            definition=definition,
            frames=frames,
            historical=historical,
            out_of_sample=out_of_sample,
            walk_forward=walk_forward,
            forward_paper=forward_paper,
            testnet_passed=bool(self.testnet_validation.report().get("passed", False)),
            operator_approved=False,
        )
        return self.validation_reports.save(str(definition["id"]), report)

    def walk_forward(self, body: dict[str, Any]) -> dict[str, Any]:
        definition = body.get("strategy") or self.get_active()
        frames = self._frames_from_body(body, definition)
        if len(frames) < 2:
            raise ValueError("Walk-forward requires at least two chronological evidence frames.")
        return {
            "strategy_id": definition["id"],
            "frame_count": len(frames),
            "walk_forward": run_walk_forward(
                definition,
                frames,
                window_size=max(2, int(body.get("window_size", body.get("walk_forward_window", max(2, len(frames) // 4))))),
                fee_bps=float(body.get("fee_bps", 5.0)),
                slippage_bps=float(body.get("slippage_bps", 2.0)),
                funding_bps=float(body.get("funding_bps", 0.0)),
                fill_mode=str(body.get("fill_mode") or "next_open"),
            ),
        }

    def validation_report(self) -> dict[str, Any]:
        definition = self.get_active()
        return self.validation_reports.load(str(definition["id"])) or {
            "strategy_id": definition["id"],
            "available": False,
        }

    def paper_status(self, runner_status: dict[str, Any]) -> dict[str, Any]:
        definition = self.get_active()
        return {
            "strategy_id": definition["id"],
            "strategy_name": definition.get("name") or definition["id"],
            "runner": runner_status,
            "forward_paper": self.forward_paper_tracker.report(),
            "mode": "paper_only",
            "live_execution": "blocked",
        }

    def paper_started(self, runner_status: dict[str, Any]) -> dict[str, Any]:
        definition = self.get_active()
        forward_paper = self.forward_paper_tracker.start(str(definition["id"]))
        return {
            "strategy_id": definition["id"],
            "strategy_name": definition.get("name") or definition["id"],
            "runner": runner_status,
            "forward_paper": forward_paper,
            "mode": "paper_only",
            "live_execution": "blocked",
        }

    def testnet_status(self) -> dict[str, Any]:
        definition = self.get_active()
        return {
            "strategy_id": definition["id"],
            "strategy_name": definition.get("name") or definition["id"],
            "testnet": self.testnet_validation.report(),
            "live_execution": "blocked",
        }

    def testnet_initialized(self, body: dict[str, Any]) -> dict[str, Any]:
        definition = self.get_active()
        report = self.testnet_validation.initialize(
            base_url=str(body.get("base_url") or "https://testnet.delta.exchange"),
            authenticated=bool(body.get("authenticated", False)),
        )
        return {
            "strategy_id": definition["id"],
            "strategy_name": definition.get("name") or definition["id"],
            "testnet": report,
            "live_execution": "blocked",
        }

    def _frames_from_body(self, body: dict[str, Any], definition: dict[str, Any]) -> list[dict[str, Any]]:
        frames = list(body.get("frames") or [])
        if not frames and body.get("source") == "stored_candles":
            frames = frames_from_candles(
                definition,
                JsonlCryptoCandleStore(self.candle_file).read_all(),
                symbol=str(body.get("symbol") or "BTCUSD"),
            )
        return frames


def _strategy_variant(definition: dict[str, Any], parameters: dict[str, Any]) -> dict[str, Any]:
    variant = deepcopy(definition)
    if "minimum_score" in parameters:
        value = float(parameters["minimum_score"])
        variant["min_trend_score"] = value
        for group in _definition_groups(variant):
            group["minimum_score"] = value
    risk = variant.setdefault("risk_policy", {})
    if "stop_loss" in parameters:
        risk["stop_loss"] = float(parameters["stop_loss"])
    if "target" in parameters:
        risk["target"] = float(parameters["target"])
    return variant


def _quality_checklist(
    *,
    definition: dict[str, Any],
    frames: list[dict[str, Any]],
    historical: dict[str, Any],
    out_of_sample: dict[str, Any],
    walk_forward: dict[str, Any],
    forward_paper: dict[str, Any],
    testnet_passed: bool,
    operator_approved: bool,
) -> dict[str, Any]:
    enabled_rule_ids = [str(rule.get("id")) for rule in _runtime_rules(definition) if rule.get("enabled", True) and rule.get("id")]
    frame_values = [frame.get("rule_values") or {} for frame in frames]
    evidence_complete = bool(enabled_rule_ids) and all(rule_id in values for values in frame_values for rule_id in enabled_rule_ids)
    stale_sources = [
        rule_id
        for values in frame_values
        for rule_id, evidence in values.items()
        if isinstance(evidence, dict) and evidence.get("is_stale") is True
    ]
    warmup_rows = [
        evidence.get("warmup")
        for values in frame_values
        for evidence in values.values()
        if isinstance(evidence, dict) and isinstance(evidence.get("warmup"), dict)
    ]
    warmup_complete = bool(warmup_rows) and all(row.get("passed") is True for row in warmup_rows)
    assumptions = historical.get("assumptions") or {}
    forward_days = float(forward_paper.get("duration_days") or 0)
    reconciliation_errors = int(forward_paper.get("reconciliation_errors") or 0)
    checklist = {
        "strategy_schema_validates": {"passed": True, "source": "strategy_definition_validation"},
        "product_ids_resolved": {"passed": False, "source": "live_guard_required"},
        "candle_warmup_complete": {"passed": warmup_complete, "source": "rule_evidence_warmup"},
        "no_stale_source_data": {"passed": not stale_sources, "source": "rule_evidence_is_stale", "failed_rules": stale_sources},
        "rule_evidence_generated": {"passed": evidence_complete, "source": "backtest_frames", "rule_count": len(enabled_rule_ids), "frame_count": len(frames)},
        "backtest_fees_slippage": {
            "passed": assumptions.get("fee_bps") is not None and assumptions.get("slippage_bps") is not None,
            "source": "historical_assumptions",
            "fee_bps": assumptions.get("fee_bps"),
            "slippage_bps": assumptions.get("slippage_bps"),
        },
        "out_of_sample_completed": {"passed": int(out_of_sample.get("frame_count") or 0) > 0, "source": "out_of_sample"},
        "walk_forward_stable": {"passed": bool(walk_forward.get("stable", False)), "source": "walk_forward"},
        "forward_paper_minimum_duration": {"passed": forward_days >= 7, "source": "forward_paper", "duration_days": forward_days},
        "testnet_execution_completed": {"passed": bool(testnet_passed), "source": "testnet_validation"},
        "reconciliation_clean": {"passed": reconciliation_errors == 0 and bool(forward_paper.get("clean", False)), "source": "forward_paper"},
        "kill_switch_tested": {"passed": False, "source": "live_guard_required"},
        "operator_approval_recorded": {"passed": bool(operator_approved), "source": "operator_approval"},
        "live_adapter_production_only": {"passed": False, "source": "live_guard_required"},
    }
    return {
        "passed": all(row.get("passed") is True for row in checklist.values()),
        "checks": checklist,
        "failed_checks": [name for name, row in checklist.items() if row.get("passed") is not True],
    }


def _runtime_rules(definition: dict[str, Any]):
    for group in definition.get("groups") or definition.get("condition_groups") or []:
        yield from group.get("rules") or []
        yield from _runtime_rules({"condition_groups": group.get("children") or []})


def _definition_groups(definition: dict[str, Any]) -> list[dict[str, Any]]:
    groups = definition.get("groups") or definition.get("condition_groups") or []
    flattened = []
    stack = list(groups)
    while stack:
        group = stack.pop(0)
        flattened.append(group)
        stack.extend(group.get("children") or [])
    return flattened
