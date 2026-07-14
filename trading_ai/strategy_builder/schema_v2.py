from __future__ import annotations

from copy import deepcopy
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from trading_ai.strategy_builder.schema import GROUP_OPERATORS, RULE_OPERATORS, RULE_TYPES


SCHEMA_VERSION_V2 = "strategy_builder.v2"
STRATEGY_STATUSES_V2 = {
    "draft",
    "backtest_ready",
    "paper_running",
    "testnet_ready",
    "live_locked",
    "archived",
}
GROUP_STAGES_V2 = {"filter", "entry", "avoid", "risk", "exit", "safety"}
GROUP_STAGE_ORDER_V2 = ["filter", "entry", "avoid", "risk", "exit", "safety"]
REQUIRED_DEPLOYMENT_GATES_V2 = ("backtest", "oos", "walk_forward", "paper", "testnet", "operator")

DEFAULT_STAGE_GROUPS_V2 = [
    {"id": "market_filters", "label": "Market Filters", "stage": "filter", "enabled": False, "operator": "ALL", "required": False, "rules": []},
    {"id": "avoid_conditions", "label": "Avoid Conditions", "stage": "avoid", "enabled": False, "operator": "NOT", "required": False, "rules": []},
    {"id": "risk_conditions", "label": "Risk Conditions", "stage": "risk", "enabled": False, "operator": "ALL", "required": False, "rules": []},
    {"id": "exit_conditions", "label": "Exit Conditions", "stage": "exit", "enabled": False, "operator": "ALL", "required": False, "rules": []},
    {"id": "safety_gates", "label": "Safety Gates", "stage": "safety", "enabled": False, "operator": "ALL", "required": False, "rules": []},
]


class StrategyRuleV2(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: str
    type: str = "indicator_condition"
    category: str | None = None
    timeframe: str = "1m"
    indicator: str | None = None
    field: str | None = None
    operator: str | None = None
    value: Any = None
    params: dict[str, Any] = Field(default_factory=dict)
    weight: float = 0.0
    required: bool = False
    enabled: bool = True
    explain: str | None = None


class StrategyGroupV2(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: str
    label: str = ""
    stage: str
    enabled: bool = True
    operator: str = "ALL"
    minimum_score: float = 0.0
    required: bool = False
    rules: list[StrategyRuleV2] = Field(default_factory=list)
    children: list["StrategyGroupV2"] = Field(default_factory=list)


class StrategyDeploymentV2(BaseModel):
    model_config = ConfigDict(extra="allow")

    mode: str = "paper"
    live_enabled: bool = False
    required_gates: list[str] = Field(default_factory=lambda: list(REQUIRED_DEPLOYMENT_GATES_V2))

    @model_validator(mode="after")
    def _live_stays_guarded(self) -> "StrategyDeploymentV2":
        if self.live_enabled is not False:
            raise ValueError("Strategy Builder v2 live_enabled must remain false until live guard activation.")
        missing = [gate for gate in REQUIRED_DEPLOYMENT_GATES_V2 if gate not in set(self.required_gates)]
        if missing:
            raise ValueError(f"Strategy Builder v2 deployment gates missing: {', '.join(missing)}.")
        return self


class StrategyDefinitionV2(BaseModel):
    model_config = ConfigDict(extra="allow")

    schema_version: Literal["strategy_builder.v2"]
    id: str
    name: str
    market: str = "shared"
    status: str = "draft"
    symbols: list[str] = Field(default_factory=list)
    timeframes: list[str] = Field(default_factory=list)
    direction_mode: str = "long_short"
    groups: list[StrategyGroupV2]
    entry_plan: dict[str, Any] = Field(default_factory=dict)
    exit_plan: dict[str, Any] = Field(default_factory=dict)
    risk_policy: dict[str, Any] = Field(default_factory=dict)
    deployment: StrategyDeploymentV2 = Field(default_factory=StrategyDeploymentV2)


def strategy_definition_v2_json_schema() -> dict[str, Any]:
    return StrategyDefinitionV2.model_json_schema()


def migrate_v1_to_v2(definition: dict[str, Any]) -> dict[str, Any]:
    if definition.get("schema_version") != "strategy_builder.v1":
        raise ValueError("Only strategy_builder.v1 definitions can be migrated to v2.")
    groups = []
    for group in definition.get("condition_groups") or []:
        stage = _stage_from_v1_group(group)
        groups.append(
            {
                "id": str(group.get("id") or "entry_trend"),
                "label": str(group.get("label") or group.get("id") or "Entry Trend"),
                "stage": stage,
                "enabled": bool(group.get("enabled", True)),
                "operator": str(group.get("operator") or "ALL").upper(),
                "minimum_score": float(group.get("minimum_score", 0.0)),
                "required": bool(group.get("required", stage in {"filter", "entry", "safety"})),
                "rules": [deepcopy(rule) for rule in group.get("rules") or []],
                "children": [deepcopy(child) for child in group.get("children") or []],
            }
        )
    for default_group in DEFAULT_STAGE_GROUPS_V2:
        if not any(row["stage"] == default_group["stage"] for row in groups):
            if default_group["stage"] == "filter":
                groups.insert(0, deepcopy(default_group))
            else:
                groups.append(deepcopy(default_group))
    groups = sorted(groups, key=lambda row: (GROUP_STAGE_ORDER_V2.index(row["stage"]), row["id"]))
    v2 = {
        "schema_version": SCHEMA_VERSION_V2,
        "id": str(definition["id"]),
        "name": str(definition.get("name") or definition["id"]),
        "market": str(definition.get("market") or "shared"),
        "status": "draft" if definition.get("status") == "archived" else "live_locked" if definition.get("status") == "live_enabled" else "draft",
        "symbols": list(definition.get("symbols") or []),
        "timeframes": sorted({str(rule.get("timeframe") or "1m") for group in definition.get("condition_groups") or [] for rule in group.get("rules") or []}),
        "direction_mode": "long_short",
        "groups": groups,
        "entry_plan": deepcopy(definition.get("entry_action") or {}),
        "exit_plan": deepcopy(definition.get("exit_action") or {}),
        "risk_policy": deepcopy(definition.get("risk_policy") or {}),
        "deployment": {
            "mode": "paper",
            "live_enabled": False,
            "required_gates": list(REQUIRED_DEPLOYMENT_GATES_V2),
        },
    }
    validate_strategy_definition_v2(v2)
    return v2


def _stage_from_v1_group(group: dict[str, Any]) -> str:
    stage = str(group.get("stage") or "").strip().lower()
    if stage in GROUP_STAGES_V2:
        return stage
    group_id = str(group.get("id") or "").lower()
    if "filter" in group_id:
        return "filter"
    if "avoid" in group_id:
        return "avoid"
    if "risk" in group_id:
        return "risk"
    if "exit" in group_id:
        return "exit"
    if "safety" in group_id or "guard" in group_id:
        return "safety"
    return "entry"


def validate_strategy_definition_v2(definition: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(definition, dict):
        raise ValueError("Strategy v2 definition must be an object.")
    try:
        StrategyDefinitionV2.model_validate(definition)
    except ValidationError as exc:
        raise ValueError(f"Invalid Strategy Builder v2 definition: {exc}") from exc
    if definition.get("schema_version") != SCHEMA_VERSION_V2:
        raise ValueError(f"schema_version must be {SCHEMA_VERSION_V2}.")
    if not str(definition.get("id") or "").strip():
        raise ValueError("Strategy id is required.")
    status = str(definition.get("status") or "draft")
    if status not in STRATEGY_STATUSES_V2:
        raise ValueError(f"Unsupported strategy status: {status}.")
    deployment = definition.get("deployment") or {}
    if deployment.get("live_enabled") is not False:
        raise ValueError("Strategy Builder v2 live_enabled must remain false until live guard activation.")
    required_gates = set(deployment.get("required_gates") or [])
    missing_gates = [gate for gate in REQUIRED_DEPLOYMENT_GATES_V2 if gate not in required_gates]
    if missing_gates:
        raise ValueError(f"Strategy Builder v2 deployment gates missing: {', '.join(missing_gates)}.")
    groups = definition.get("groups")
    if not isinstance(groups, list) or not groups:
        raise ValueError("At least one v2 group is required.")
    seen: set[str] = set()
    for group in groups:
        _validate_group_v2(group, seen)
    return definition


def _validate_group_v2(group: dict[str, Any], seen: set[str]) -> None:
    if not isinstance(group, dict):
        raise ValueError("Strategy v2 groups must be objects.")
    stage = str(group.get("stage") or "")
    if stage not in GROUP_STAGES_V2:
        raise ValueError(f"Unsupported group stage: {stage}.")
    operator = str(group.get("operator") or "").upper()
    if operator not in GROUP_OPERATORS:
        raise ValueError(f"Unsupported group operator: {operator}.")
    for rule in group.get("rules") or []:
        _validate_rule_v2(rule, seen)
    for child in group.get("children") or []:
        _validate_group_v2({**child, "stage": child.get("stage") or stage}, seen)


def _validate_rule_v2(rule: dict[str, Any], seen: set[str]) -> None:
    rule_id = str(rule.get("id") or "")
    if not rule_id or rule_id in seen:
        raise ValueError("Rule ids must be present and unique.")
    seen.add(rule_id)
    rule_type = str(rule.get("type") or "indicator_condition")
    if rule_type not in RULE_TYPES and rule_type not in {"indicator", "risk", "execution", "market_microstructure_condition"}:
        raise ValueError(f"Unsupported rule type for {rule_id}: {rule_type}.")
    operator = str(rule.get("operator") or "")
    if operator and operator not in RULE_OPERATORS:
        raise ValueError(f"Unsupported rule operator for {rule_id}: {operator}.")
    weight = float(rule.get("weight", 0.0))
    if weight < 0 or weight > 100:
        raise ValueError(f"Rule weight must be between 0 and 100: {rule_id}.")
