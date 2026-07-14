from __future__ import annotations

from copy import deepcopy
from typing import Any

from trading_ai.strategy_builder.schema_v2 import (
    REQUIRED_DEPLOYMENT_GATES_V2,
    SCHEMA_VERSION_V2,
    validate_strategy_definition_v2,
)


DEFAULT_DEPLOYMENT_GATES = list(REQUIRED_DEPLOYMENT_GATES_V2)


def compile_canvas_to_v2(canvas: dict[str, Any]) -> dict[str, Any]:
    """Compile UI canvas blocks into a deterministic strategy_builder.v2 definition."""
    if not isinstance(canvas, dict):
        raise ValueError("Canvas payload must be an object.")
    deployment = canvas.get("deployment") or {}
    if deployment.get("live_enabled") is not None and deployment.get("live_enabled") is not False:
        raise ValueError("Canvas deployment cannot request live_enabled; use live guard activation.")
    groups = [_compile_group(block) for block in canvas.get("blocks") or [] if _is_group_block(block)]
    if not groups:
        groups = [{"id": "entry_conditions", "label": "Entry Conditions", "stage": "entry", "enabled": True, "operator": "ALL", "required": True, "rules": []}]
    definition = {
        "schema_version": SCHEMA_VERSION_V2,
        "id": str(canvas.get("id") or canvas.get("strategy_id") or "draft_strategy"),
        "name": str(canvas.get("name") or "Draft Strategy"),
        "market": str(canvas.get("market") or "delta_india"),
        "status": str(canvas.get("status") or "draft"),
        "symbols": list(canvas.get("symbols") or []),
        "timeframes": list(canvas.get("timeframes") or _timeframes_from_groups(groups)),
        "direction_mode": str(canvas.get("direction_mode") or "long_short"),
        "groups": groups,
        "entry_plan": deepcopy(canvas.get("entry_plan") or _block_config(canvas, "entry_planner")),
        "exit_plan": deepcopy(canvas.get("exit_plan") or _block_config(canvas, "exit_manager")),
        "risk_policy": deepcopy(canvas.get("risk_policy") or _block_config(canvas, "risk_sizing")),
        "deployment": {
            "mode": str(deployment.get("mode") or "paper"),
            "live_enabled": False,
            "required_gates": list(deployment.get("required_gates") or DEFAULT_DEPLOYMENT_GATES),
        },
    }
    validate_strategy_definition_v2(definition)
    return definition


def _is_group_block(block: dict[str, Any]) -> bool:
    return isinstance(block, dict) and str(block.get("type") or "") in {
        "market_filter",
        "entry_conditions",
        "avoid_conditions",
        "risk_rules",
        "exit_rules",
        "safety_gates",
        "group",
    }


def _compile_group(block: dict[str, Any]) -> dict[str, Any]:
    block_type = str(block.get("type") or "group")
    stage = {
        "market_filter": "filter",
        "entry_conditions": "entry",
        "avoid_conditions": "avoid",
        "risk_rules": "risk",
        "exit_rules": "exit",
        "safety_gates": "safety",
    }.get(block_type, str(block.get("stage") or "entry"))
    return {
        "id": str(block.get("id") or stage),
        "label": str(block.get("label") or block.get("name") or stage.replace("_", " ").title()),
        "stage": stage,
        "enabled": bool(block.get("enabled", True)),
        "operator": str(block.get("operator") or "ALL").upper(),
        "minimum_score": float(block.get("minimum_score", 0.0)),
        "required": bool(block.get("required", stage in {"filter", "entry", "safety"})),
        "rules": [deepcopy(rule) for rule in block.get("rules") or []],
        "children": [deepcopy(child) for child in block.get("children") or []],
    }


def _block_config(canvas: dict[str, Any], block_type: str) -> dict[str, Any]:
    for block in canvas.get("blocks") or []:
        if isinstance(block, dict) and block.get("type") == block_type:
            return deepcopy(block.get("config") or {})
    return {}


def _timeframes_from_groups(groups: list[dict[str, Any]]) -> list[str]:
    values = sorted({str(rule.get("timeframe")) for group in groups for rule in group.get("rules") or [] if rule.get("timeframe")})
    return values or ["1m"]
