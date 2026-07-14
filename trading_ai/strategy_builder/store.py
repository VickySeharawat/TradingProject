from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from typing import Any

from trading_ai.strategy_builder.schema import (
    SCHEMA_VERSION,
    migrate_profile_to_strategy,
    validate_strategy_definition,
)
from trading_ai.strategy_builder.schema_v2 import SCHEMA_VERSION_V2, validate_strategy_definition_v2


class StrategyDefinitionStore:
    def __init__(self, file_path: str = "data/strategy_builder/strategies.json") -> None:
        self.file_path = Path(file_path)

    def load(self, profile_payload: dict[str, Any] | None = None) -> dict[str, Any]:
        if not self.file_path.exists():
            payload = self.from_profiles(profile_payload or {})
            return self.save(payload)
        try:
            payload = json.loads(self.file_path.read_text(encoding="utf-8-sig"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid strategy builder store: {exc}") from exc
        return self._normalize(payload)

    def save(self, payload: dict[str, Any]) -> dict[str, Any]:
        normalized = self._normalize(payload)
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        self.file_path.write_text(
            json.dumps(normalized, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        return normalized

    def active(
        self,
        market: str,
        profile_payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        payload = self.load(profile_payload)
        strategy_id = str((payload.get("active_strategy_by_market") or {}).get(market) or "")
        strategies = payload["strategies"]
        if strategy_id not in strategies:
            candidates = [row for row in strategies.values() if row.get("market") in {market, "shared"}]
            if not candidates:
                raise ValueError(f"No strategy is available for market: {market}.")
            return deepcopy(candidates[0])
        return deepcopy(strategies[strategy_id])

    def upsert(
        self,
        definition: dict[str, Any],
        *,
        activate_for_market: bool = True,
        profile_payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        _validate_any_strategy_definition(definition)
        payload = self.load(profile_payload)
        strategy_id = str(definition["id"])
        payload["strategies"][strategy_id] = deepcopy(definition)
        if activate_for_market:
            payload["active_strategy_by_market"][str(definition["market"])] = strategy_id
        return self.save(payload)

    def list_definitions(self, profile_payload: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        payload = self.load(profile_payload)
        return [deepcopy(row) for row in payload["strategies"].values()]

    def clone(
        self,
        source_id: str,
        new_id: str,
        *,
        name: str | None = None,
        profile_payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        payload = self.load(profile_payload)
        if source_id not in payload["strategies"]:
            raise ValueError(f"Strategy not found: {source_id}.")
        if new_id in payload["strategies"]:
            raise ValueError(f"Strategy already exists: {new_id}.")
        clone = deepcopy(payload["strategies"][source_id])
        clone.update({
            "id": new_id,
            "name": name or f"{clone['name']} Copy",
            "status": "draft",
            "updated_at": datetime.now(timezone.utc).isoformat(),
        })
        _validate_any_strategy_definition(clone)
        payload["strategies"][new_id] = clone
        self.save(payload)
        return deepcopy(clone)

    def archive(
        self,
        strategy_id: str,
        *,
        profile_payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        payload = self.load(profile_payload)
        if strategy_id not in payload["strategies"]:
            raise ValueError(f"Strategy not found: {strategy_id}.")
        if strategy_id in payload["active_strategy_by_market"].values():
            raise ValueError("Active strategy cannot be archived; activate another strategy first.")
        row = deepcopy(payload["strategies"][strategy_id])
        row["status"] = "archived"
        row["updated_at"] = datetime.now(timezone.utc).isoformat()
        payload["strategies"][strategy_id] = row
        self.save(payload)
        return deepcopy(row)

    @staticmethod
    def from_profiles(profile_payload: dict[str, Any]) -> dict[str, Any]:
        profiles = profile_payload.get("profiles") or {}
        strategies = {
            str(profile_id): migrate_profile_to_strategy(str(profile_id), profile)
            for profile_id, profile in profiles.items()
            if isinstance(profile, dict)
        }
        if not strategies:
            raise ValueError("A strategy profile payload is required for initial migration.")
        active_profiles = profile_payload.get("active_profiles") or {}
        return {
            "schema_version": SCHEMA_VERSION,
            "active_strategy_by_market": {
                str(market): str(strategy_id)
                for market, strategy_id in active_profiles.items()
                if strategy_id in strategies
            },
            "strategies": strategies,
        }

    @staticmethod
    def _normalize(payload: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(payload, dict) or payload.get("schema_version") != SCHEMA_VERSION:
            raise ValueError(f"Strategy builder store must use {SCHEMA_VERSION}.")
        strategies = payload.get("strategies")
        if not isinstance(strategies, dict) or not strategies:
            raise ValueError("Strategy builder store requires at least one strategy.")
        normalized: dict[str, Any] = {}
        for strategy_id, definition in strategies.items():
            if not isinstance(definition, dict):
                raise ValueError(f"Invalid strategy definition: {strategy_id}.")
            _validate_any_strategy_definition(definition)
            if str(definition["id"]) != str(strategy_id):
                raise ValueError(f"Strategy key/id mismatch: {strategy_id}.")
            normalized[str(strategy_id)] = deepcopy(definition)
        active = {
            str(market): str(strategy_id)
            for market, strategy_id in (payload.get("active_strategy_by_market") or {}).items()
            if str(strategy_id) in normalized
        }
        return {
            "schema_version": SCHEMA_VERSION,
            "active_strategy_by_market": active,
            "strategies": normalized,
        }


class SQLiteStrategyDefinitionStore(StrategyDefinitionStore):
    """SQLite-backed Strategy Builder store with the same public API."""

    def __init__(self, file_path: str = "data/strategy_builder/strategies.sqlite3") -> None:
        self.file_path = Path(file_path)

    def load(self, profile_payload: dict[str, Any] | None = None) -> dict[str, Any]:
        self._ensure_schema()
        with self._connection() as connection:
            strategies = {
                row[0]: json.loads(row[1])
                for row in connection.execute("SELECT strategy_id, definition_json FROM strategy_definitions")
            }
            active = {
                row[0]: row[1]
                for row in connection.execute("SELECT market, strategy_id FROM active_strategy_by_market")
            }
        if not strategies:
            payload = self.from_profiles(profile_payload or {})
            return self.save(payload)
        return self._normalize({
            "schema_version": SCHEMA_VERSION,
            "active_strategy_by_market": active,
            "strategies": strategies,
        })

    def save(self, payload: dict[str, Any]) -> dict[str, Any]:
        normalized = self._normalize(payload)
        self._ensure_schema()
        with self._connection() as connection:
            connection.execute("DELETE FROM strategy_definitions")
            connection.execute("DELETE FROM active_strategy_by_market")
            for strategy_id, definition in normalized["strategies"].items():
                connection.execute(
                    """
                    INSERT INTO strategy_definitions(strategy_id, market, status, schema_version, definition_json, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        strategy_id,
                        str(definition.get("market") or ""),
                        str(definition.get("status") or ""),
                        str(definition.get("schema_version") or ""),
                        json.dumps(definition, sort_keys=True, separators=(",", ":")),
                        str(definition.get("updated_at") or ""),
                    ),
                )
            for market, strategy_id in normalized["active_strategy_by_market"].items():
                connection.execute(
                    "INSERT INTO active_strategy_by_market(market, strategy_id) VALUES (?, ?)",
                    (market, strategy_id),
                )
        return normalized

    def _connect(self) -> sqlite3.Connection:
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.file_path, timeout=30)
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 30000")
        return connection

    @contextmanager
    def _connection(self):
        connection = self._connect()
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def _ensure_schema(self) -> None:
        with self._connection() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS strategy_definitions (
                    strategy_id TEXT PRIMARY KEY,
                    market TEXT NOT NULL,
                    status TEXT NOT NULL,
                    schema_version TEXT NOT NULL,
                    definition_json TEXT NOT NULL,
                    updated_at TEXT
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS active_strategy_by_market (
                    market TEXT PRIMARY KEY,
                    strategy_id TEXT NOT NULL
                )
                """
            )


def _validate_any_strategy_definition(definition: dict[str, Any]) -> dict[str, Any]:
    schema_version = definition.get("schema_version")
    if schema_version == SCHEMA_VERSION:
        return validate_strategy_definition(definition)
    if schema_version == SCHEMA_VERSION_V2:
        return validate_strategy_definition_v2(definition)
    raise ValueError(f"Unsupported strategy schema_version: {schema_version}.")
