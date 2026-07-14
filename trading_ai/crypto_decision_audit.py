from __future__ import annotations

from dataclasses import asdict, is_dataclass, replace
from datetime import datetime, timedelta
from enum import Enum
import json
from pathlib import Path
from typing import Any

from trading_ai.crypto_candle_capture import JsonlCryptoCandleStore
from trading_ai.crypto_intelligence_capture import JsonlCryptoIntelligenceStore
from trading_ai.data_engine.feature_engine import FeatureEngine
from trading_ai.data_engine.indian_market_data import OhlcCandle
from trading_ai.models import Bias, MarketContext, RiskLevel, Strategy, TradeRecommendation
from trading_ai.strategy_profile import (
    StrategyProfileStore,
    StrategyProfileScore,
    apply_strategy_profile_gate,
    evaluate_strategy_profile,
)
from trading_ai.strategy_builder import (
    StrategyDefinitionStore,
    apply_builder_preview_to_recommendation,
    preview_strategy_from_candles,
)


def run_crypto_decision_audit(
    *,
    symbol: str = "BTCUSD",
    candle_file: str = "data/delta_crypto_mark_candles.jsonl",
    intelligence_file: str = "data/delta_intelligence_observations.jsonl",
    profile_file: str = "data/strategy_profiles.json",
    builder_file: str | None = None,
    as_of: str | None = None,
    reference_vwap: float | None = None,
    reference_values: dict[str, float] | None = None,
    reference_source: str = "manual",
    tolerance_pct: float = 0.05,
) -> dict[str, Any]:
    normalized_symbol = symbol.strip().upper()
    candles = [
        candle
        for candle in JsonlCryptoCandleStore(candle_file).read_symbol(normalized_symbol)
        if candle.interval_seconds == 60
    ]
    if not candles:
        raise ValueError(f"No 1m crypto candles found for {normalized_symbol}.")
    candles.sort(key=lambda item: item.interval_start)
    selected = _select_candle(candles, as_of)
    replay = [candle for candle in candles if candle.interval_start <= selected.interval_start]
    if not replay:
        raise ValueError(f"No candles available at or before {selected.interval_start.isoformat()}.")

    engine = FeatureEngine()
    intelligence = _latest_intelligence(
        symbol=normalized_symbol,
        file_path=intelligence_file,
        selected_at=selected.interval_start,
        current_live=as_of is None,
    )
    context: MarketContext | None = None
    features = None
    for index, candle in enumerate(replay, start=1):
        context = _context_from_candle(
            candle,
            candle_history_count=index,
            intelligence=intelligence if candle == selected else None,
        )
        features = engine.build(context)

    if context is None or features is None:
        raise ValueError("Feature build failed because no replay candles were available.")

    profile_store = StrategyProfileStore(profile_file)
    profile_payload = profile_store.load()
    profile = profile_store.active_profile("crypto")
    builder_path = builder_file or _default_builder_file(profile_file)
    strategy_definition = StrategyDefinitionStore(builder_path).active("crypto", profile_payload)
    recommendation = _base_crypto_recommendation(normalized_symbol)
    profile_score = evaluate_strategy_profile(profile, features, None)
    builder_preview = None
    if any(group.get("enabled", True) for group in strategy_definition.get("condition_groups") or []):
        builder_preview = preview_strategy_from_candles(
            strategy_definition,
            candles=replay,
            features=features,
        )
        profiled = apply_builder_preview_to_recommendation(recommendation, builder_preview)
    else:
        profiled = apply_strategy_profile_gate(recommendation, profile_score)
    timeframe_candles = _timeframe_candles(
        engine,
        symbol=normalized_symbol,
        selected=selected,
    )
    reference_map = _reference_map(
        profile=profile,
        reference_values=reference_values,
        reference_vwap=reference_vwap,
    )
    indicator_reference_checks = _indicator_reference_checks(
        profile=profile,
        selected=selected,
        timeframe_candles=timeframe_candles,
        reference_values=reference_map,
        reference_source=reference_source,
        tolerance_pct=tolerance_pct,
    )

    report = {
        "market": "crypto",
        "symbol": normalized_symbol,
        "generated_at": datetime.now().isoformat(),
        "inputs": {
            "candle_file": candle_file,
            "intelligence_file": intelligence_file,
            "profile_file": profile_file,
            "builder_file": builder_path,
            "as_of": as_of,
            "reference_source": reference_source,
            "tolerance_pct": tolerance_pct,
        },
        "data_window": {
            "candles_loaded": len(candles),
            "candles_replayed": len(replay),
            "first_candle": replay[0].interval_start.isoformat(),
            "selected_candle": selected.interval_start.isoformat(),
            "last_candle": candles[-1].interval_start.isoformat(),
        },
        "vwap_check": _primary_vwap_check(indicator_reference_checks),
        "indicator_reference_checks": indicator_reference_checks,
        "market_data_used": _market_data_used(selected, intelligence),
        "strategy_profile": {
            "name": profile.name,
            "market": profile.market,
            "entry_gate_enabled": profile.entry_gate_enabled,
            "min_trend_score": profile.min_trend_score,
            "trend_rules": [_json_ready(rule) for rule in profile.trend_rules],
            "score": profile_score.to_dict(),
        },
        "strategy_builder": {
            "id": strategy_definition.get("id"),
            "name": strategy_definition.get("name"),
            "market": strategy_definition.get("market"),
            "enabled": builder_preview is not None,
            "definition": _json_ready(strategy_definition),
            "preview": _json_ready(builder_preview),
        },
        "timeframe_framework": _timeframe_framework(features),
        "recommendation_after_trend_gate": _json_ready(profiled),
        "execution_risk_gate": {
            "applied": False,
            "reason": (
                "Crypto decision audit is trend-only. Funding and bid/ask spread "
                "remain visible as market context but do not "
                "reject this audit."
            ),
        },
        "decision_gate_explanations": _decision_gate_explanations(
            list(profiled.rejected_reasons),
            features=features,
            profile_score=profile_score,
            builder_preview=builder_preview,
        ),
        "paper_signal": {
            "would_create_order": bool(profiled.legs and not profiled.rejected_reasons),
            "direction": profiled.direction.value,
            "confidence": profiled.confidence,
            "strategy": profiled.strategy.value,
            "rejected_reasons": list(profiled.rejected_reasons),
        },
    }
    report["audit_validation"] = _audit_validation(report)
    report["findings"] = _findings(report)
    return report


def write_crypto_decision_audit_report(
    report: dict[str, Any],
    *,
    json_file: str = "reports/crypto_decision_audit.json",
    markdown_file: str = "reports/crypto_decision_audit.md",
) -> None:
    json_path = Path(json_file)
    md_path = Path(markdown_file)
    json_path.parent.mkdir(parents=True, exist_ok=True)
    md_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
    md_path.write_text(render_crypto_decision_audit_markdown(report), encoding="utf-8")


def render_crypto_decision_audit_markdown(report: dict[str, Any]) -> str:
    vwap = report["vwap_check"]
    profile_score = report["strategy_profile"]["score"]
    builder = report.get("strategy_builder") or {}
    builder_preview = builder.get("preview") or {}
    paper = report["paper_signal"]
    rows = [
        "# Crypto Decision Audit",
        "",
        f"- Symbol: `{report['symbol']}`",
        f"- Selected candle: `{report['data_window']['selected_candle']}`",
        f"- Candles replayed: `{report['data_window']['candles_replayed']}`",
        f"- Audit status: `{report['audit_validation']['status']}`",
        f"- Paper signal: `{'CREATED' if paper['would_create_order'] else 'REJECTED'}`",
        "",
        "## Audit Validation",
        "",
        f"- Status: `{report['audit_validation']['status']}`",
        f"- Failed reference checks: `{len(report['audit_validation']['failed_reference_checks'])}`",
        "",
    ]
    failures = report["audit_validation"]["failed_reference_checks"]
    if failures:
        rows.extend(
            [
                "| Rule | Timeframe | Indicator | Agent Value | Reference Value | Difference pct | Tolerance pct | Reason |",
                "|---|---|---|---:|---:|---:|---:|---|",
            ]
        )
        for item in failures:
            rows.append(
                "| {rule_id} | {timeframe} | {indicator} | {agent_value} | {reference_value} | {difference_pct} | {tolerance_pct} | {reason} |".format(
                    **item
                )
            )
        rows.append("")
    else:
        rows.extend(["- No reference validation failure.", ""])
    rows.extend(
        [
        "## Active VWAP Reference Check",
        "",
        f"- Strategy rule: `{vwap['rule_id']}`",
        f"- Timeframe: `{vwap['timeframe']}`",
        f"- Captured/agent VWAP: `{vwap['agent_vwap']}`",
        f"- Agent close: `{vwap['agent_close']}`",
        f"- Reference VWAP: `{vwap['reference_vwap']}`",
        f"- Reference source: `{vwap['reference_source']}`",
        f"- Difference: `{vwap['difference_pct']}` pct",
        f"- Tolerance: `{vwap['tolerance_pct']}` pct",
        f"- Status: `{vwap['status']}`",
        f"- Agent `price_vs_vwap_pct`: `{vwap['agent_price_vs_vwap_pct']}`",
        f"- Trading effect: `{vwap['trading_effect']}`",
        f"- Note: {vwap['note']}",
        "",
        "### VWAP Formula Used By Agent",
        "",
        f"- Agent direction: `{'bullish' if vwap['agent_price_vs_vwap_pct'] is not None and vwap['agent_price_vs_vwap_pct'] > 0 else 'bearish' if vwap['agent_price_vs_vwap_pct'] is not None and vwap['agent_price_vs_vwap_pct'] < 0 else 'neutral' if vwap['agent_price_vs_vwap_pct'] == 0 else 'unavailable'}`",
        "- Formula: `(agent close - agent VWAP) / agent VWAP * 100`",
        "",
        "## Market Data Used",
        "",
        f"- Candle source: `{report['market_data_used']['candle_source']}`",
        f"- Intelligence source: `{report['market_data_used']['intelligence_source']}`",
        f"- Intelligence timestamp: `{report['market_data_used']['intelligence_timestamp']}`",
        f"- Mark price: `{report['market_data_used']['mark_price']}`",
        f"- Funding rate: `{report['market_data_used']['funding_rate']}`",
        f"- Top-15 depth imbalance: `{report['market_data_used']['top15_depth_imbalance']}`",
        f"- Execution risk gate: `not applied`",
        f"- Risk note: {report['execution_risk_gate']['reason']}",
        "",
        "## Timeframe Framework",
        "",
        "| Timeframe | VWAP Available | Direction | Price vs VWAP pct |",
        "|---|---:|---:|---:|",
        ]
    )
    for timeframe, item in report["timeframe_framework"].items():
        rows.append(
            f"| {timeframe} | {item['vwap_available']} | {item['direction']} | {item['price_vs_vwap_pct']} |"
        )
    rows.extend(
        [
            "",
        "## Strategy Profile",
            "",
            f"- Profile: `{report['strategy_profile']['name']}`",
            f"- Entry gate enabled: `{report['strategy_profile']['entry_gate_enabled']}`",
            f"- Trend score: `{profile_score['score']}`",
            f"- Direction: `{profile_score['direction']}`",
        f"- Profile passed: `{profile_score['passed']}`",
        f"- Strategy Builder: `{builder.get('name')}`",
        f"- Builder gate enabled: `{builder.get('enabled')}`",
        f"- Builder decision: `{builder_preview.get('decision', 'not_applied')}`",
        "",
        "### Active Strategy Rules",
            "",
            "| Rule | Timeframe | Indicator | Required | Weight | Reference Status | Agent Value | Reference Value | Diff pct |",
            "|---|---|---|---:|---:|---|---:|---:|---:|",
        ]
    )
    for item in report["indicator_reference_checks"]:
        rows.append(
            "| {rule_id} | {timeframe} | {indicator} | {required} | {weight} | {status} | {agent_value} | {reference_value} | {difference_pct} |".format(
                **item
            )
        )
    rows.extend(
        [
            "",
            "### Indicator Rows",
            "",
            "| Timeframe | Indicator | Direction | Score | Available | Reason |",
            "|---|---|---:|---:|---:|---|",
        ]
    )
    for item in profile_score["indicators"]:
        rows.append(
            "| {timeframe} | {indicator} | {direction} | {score} | {available} | {reason} |".format(
                **item
            )
        )
    if builder_preview:
        rows.extend(
            [
                "",
                "### Strategy Builder Preview",
                "",
                f"- Decision: `{builder_preview['decision']}`",
                f"- Direction: `{builder_preview['direction']}`",
                f"- Passed: `{builder_preview['passed']}`",
                "",
                "| Group | Direction | Score | Passed | Required Passed |",
                "|---|---|---:|---:|---:|",
            ]
        )
        for group in builder_preview.get("groups") or []:
            rows.append(
                f"| {group.get('label') or group.get('id')} | {group.get('direction')} | {group.get('score')} | {group.get('passed')} | {group.get('required_passed')} |"
            )
    rows.extend(
        [
        ]
    )
    rows.extend(
        [
            "",
            "## Why Paper Signal Was Rejected",
            "",
        ]
    )
    rejected = paper["rejected_reasons"] or ["No rejection. Paper signal would be created."]
    for reason in rejected:
        explanation = report["decision_gate_explanations"].get(reason)
        rows.append(f"- {reason}" + (f" - {explanation}" if explanation else ""))
    rows.extend(["", "## Findings", ""])
    rows.extend(f"- {finding}" for finding in report["findings"])
    rows.append("")
    return "\n".join(rows)


def _base_crypto_recommendation(symbol: str) -> TradeRecommendation:
    return TradeRecommendation(
        symbol=symbol,
        strategy=Strategy.CRYPTO_PERPETUAL_MOMENTUM,
        direction=Bias.NO_TRADE,
        legs=[],
        confidence=0.0,
        risk_level=RiskLevel.MODERATE,
        position_size=0.0,
        reasons=["Strategy Builder/Profile rules are the sole decision source."],
        agent_consensus={},
        execution_mode="PAPER_CRYPTO",
        approved=False,
    )


def _context_from_candle(
    candle: OhlcCandle,
    *,
    candle_history_count: int,
    intelligence: dict[str, Any] | None = None,
) -> MarketContext:
    snapshot = candle.to_snapshot()
    features = intelligence.get("features", {}) if intelligence else {}
    best_bid = _float_or_none(features.get("best_bid"))
    best_ask = _float_or_none(features.get("best_ask"))
    snapshot = replace(
        snapshot,
        regime_hint="delta_crypto_audit",
        mark_price=_float_or_none(features.get("mark_price")) or candle.close,
        spot_price=_float_or_none(features.get("spot_price")) or candle.close,
        funding_rate=_float_or_none(features.get("funding_rate")),
        best_bid=best_bid,
        best_ask=best_ask,
        bid_quantity=int(float(features.get("bid_quantity") or 0)),
        ask_quantity=int(float(features.get("ask_quantity") or 0)),
        turnover=_float_or_none(features.get("turnover")),
        peer_correlation=_float_or_none(features.get("btc_eth_correlation")),
        crypto_candle_history_count=int(features.get("candle_history_count") or candle_history_count),
        crypto_mark_history_count=candle_history_count,
        crypto_candle_return_pct=_float_or_none(features.get("candle_return_pct")) or (
            ((candle.close - candle.open) / candle.open) * 100 if candle.open else None
        ),
        crypto_candle_volatility_pct=_float_or_none(features.get("candle_volatility_pct")),
        crypto_top15_depth_available=bool(features.get("top15_depth_available")),
        crypto_top15_depth_imbalance=_float_or_none(features.get("top15_depth_imbalance")),
        crypto_top15_bid_quantity=float(features.get("top15_bid_quantity") or 0.0),
        crypto_top15_ask_quantity=float(features.get("top15_ask_quantity") or 0.0),
        crypto_trade_flow_available=bool(features.get("trade_flow_available")),
        crypto_aggressive_buy_volume=float(features.get("aggressive_buy_volume") or 0.0),
        crypto_aggressive_sell_volume=float(features.get("aggressive_sell_volume") or 0.0),
        crypto_trade_flow_imbalance=_float_or_none(features.get("trade_flow_imbalance")),
        crypto_trade_flow_window_seconds=int(features.get("trade_flow_window_seconds") or 0),
        crypto_funding_history_count=int(features.get("funding_history_count") or 0),
        crypto_funding_percentile=_float_or_none(features.get("funding_percentile")),
        crypto_oi_history_count=int(features.get("oi_history_count") or 0),
        crypto_oi_percentile=_float_or_none(features.get("oi_percentile")),
        crypto_exchange_status=features.get("exchange_status"),
        crypto_exchange_event=features.get("exchange_event"),
        crypto_long_account_ratio=_float_or_none(features.get("long_account_ratio")),
        crypto_short_account_ratio=_float_or_none(features.get("short_account_ratio")),
        crypto_long_liquidation_notional=_float_or_none(features.get("long_liquidation_notional")),
        crypto_short_liquidation_notional=_float_or_none(features.get("short_liquidation_notional")),
        crypto_liquidation_window_seconds=int(features.get("liquidation_window_seconds") or 0),
    )
    return MarketContext(snapshot=snapshot)


def _select_candle(candles: list[OhlcCandle], as_of: str | None) -> OhlcCandle:
    if not as_of:
        return candles[-1]
    target = datetime.fromisoformat(as_of)
    eligible = [candle for candle in candles if candle.interval_start <= target]
    if not eligible:
        raise ValueError(f"No candle found at or before {as_of}.")
    return eligible[-1]


def _timeframe_candles(
    engine: FeatureEngine,
    *,
    symbol: str,
    selected: OhlcCandle,
) -> dict[str, OhlcCandle | None]:
    return {
        "1m": selected,
        "5m": _latest_completed_timeframe_candle(engine, symbol, 300),
        "15m": _latest_completed_timeframe_candle(engine, symbol, 900),
    }


def _latest_completed_timeframe_candle(
    engine: FeatureEngine,
    symbol: str,
    interval_seconds: int,
) -> OhlcCandle | None:
    builder = engine.timeframe_candles.get(interval_seconds)
    if builder is None:
        return None
    completed = builder.completed(symbol)
    return completed[-1] if completed else None


def _reference_map(
    *,
    profile,
    reference_values: dict[str, float] | None,
    reference_vwap: float | None,
) -> dict[str, float]:
    result = {
        str(key).strip().lower(): float(value)
        for key, value in (reference_values or {}).items()
    }
    if reference_vwap is not None and not any(
        key.endswith(":vwap") or key == "vwap" for key in result
    ):
        active_vwap_rules = [
            rule for rule in profile.trend_rules if rule.enabled and rule.indicator == "vwap"
        ]
        first_timeframe = active_vwap_rules[0].timeframe if active_vwap_rules else "1m"
        result[f"{first_timeframe}:vwap"] = float(reference_vwap)
    return result


def _indicator_reference_checks(
    *,
    profile,
    selected: OhlcCandle,
    timeframe_candles: dict[str, OhlcCandle | None],
    reference_values: dict[str, float],
    reference_source: str,
    tolerance_pct: float,
) -> list[dict[str, Any]]:
    checks = []
    for rule in profile.trend_rules:
        if not rule.enabled:
            continue
        key = f"{rule.timeframe}:{rule.indicator}".lower()
        reference = reference_values.get(key)
        if reference is None:
            reference = reference_values.get(rule.indicator.lower())
        if rule.indicator == "vwap":
            candle = timeframe_candles.get(rule.timeframe)
            checks.append(
                _vwap_reference_check(
                    rule=rule,
                    candle=candle,
                    selected=selected,
                    reference=reference,
                    reference_source=reference_source,
                    tolerance_pct=tolerance_pct,
                )
            )
            continue
        checks.append(
            {
                "rule_id": rule.id,
                "timeframe": rule.timeframe,
                "indicator": rule.indicator,
                "required": rule.required,
                "weight": rule.weight,
                "status": "not_reference_checked",
                "reference_supported": False,
                "reference_value": reference,
                "agent_value": None,
                "agent_close": float(selected.close),
                "difference_pct": None,
                "tolerance_pct": tolerance_pct,
                "direction": "see_strategy_profile_score",
                "trading_effect": (
                    "Profile rule is evaluated by the Strategy Profile score. "
                    "External manual reference comparison currently exists for VWAP rules."
                ),
                "note": "No external reference adapter is implemented for this indicator yet.",
            }
        )
    return checks


def _vwap_reference_check(
    *,
    rule,
    candle: OhlcCandle | None,
    selected: OhlcCandle,
    reference: float | None,
    reference_source: str,
    tolerance_pct: float,
) -> dict[str, Any]:
    agent_vwap = float(candle.vwap) if candle is not None else None
    agent_close = float(candle.close) if candle is not None else float(selected.close)
    diff = None
    ref = float(reference) if reference is not None else None
    status = "reference_not_provided"
    if candle is None:
        status = "agent_value_unavailable"
    elif reference is not None:
        diff = abs(agent_vwap - ref) / ref * 100 if ref else None
        status = "pass" if diff is not None and diff <= tolerance_pct else "fail"
    price_vs_vwap_pct = (
        ((agent_close - agent_vwap) / agent_vwap) * 100
        if agent_vwap not in {None, 0.0}
        else None
    )
    direction = (
        "bullish"
        if price_vs_vwap_pct is not None and price_vs_vwap_pct > 0
        else "bearish"
        if price_vs_vwap_pct is not None and price_vs_vwap_pct < 0
        else "neutral"
        if price_vs_vwap_pct == 0
        else "unavailable"
    )
    return {
        "rule_id": rule.id,
        "timeframe": rule.timeframe,
        "indicator": "vwap",
        "required": rule.required,
        "weight": rule.weight,
        "status": status,
        "reference_supported": True,
        "reference_source": reference_source,
        "reference_value": ref,
        "agent_value": agent_vwap,
        "agent_vwap": agent_vwap,
        "agent_close": agent_close,
        "agent_candle_start": candle.interval_start.isoformat() if candle else None,
        "agent_price_vs_vwap_pct": (
            round(float(price_vs_vwap_pct), 6)
            if price_vs_vwap_pct is not None
            else None
        ),
        "difference_pct": round(diff, 6) if diff is not None else None,
        "tolerance_pct": tolerance_pct,
        "direction": direction,
        "trading_effect": (
            "diagnostic_only; active Strategy Profile still decides entry through "
            "its saved trend rule and gate settings"
        ),
        "note": (
            "This check exists because the active Strategy Profile contains a VWAP "
            f"rule on {rule.timeframe}."
        ),
    }


def _primary_vwap_check(
    indicator_reference_checks: list[dict[str, Any]],
) -> dict[str, Any]:
    vwap_checks = [
        item for item in indicator_reference_checks if item.get("indicator") == "vwap"
    ]
    selected = next(
        (item for item in vwap_checks if item.get("reference_value") is not None),
        vwap_checks[0] if vwap_checks else None,
    )
    if selected is None:
        return {
            "status": "not_applicable",
            "timeframe": None,
            "rule_id": None,
            "reference_source": None,
            "reference_vwap": None,
            "agent_vwap": None,
            "agent_close": None,
            "agent_price_vs_vwap_pct": None,
            "difference_pct": None,
            "tolerance_pct": None,
            "trading_effect": "not_applicable",
            "note": "Active crypto Strategy Profile has no enabled VWAP rule.",
        }
    return {
        "status": selected["status"],
        "timeframe": selected["timeframe"],
        "rule_id": selected["rule_id"],
        "reference_source": selected.get("reference_source"),
        "reference_vwap": selected["reference_value"],
        "agent_vwap": selected["agent_vwap"],
        "agent_close": selected["agent_close"],
        "agent_price_vs_vwap_pct": selected["agent_price_vs_vwap_pct"],
        "difference_pct": selected["difference_pct"],
        "tolerance_pct": selected["tolerance_pct"],
        "trading_effect": selected["trading_effect"],
        "note": selected["note"],
    }


def _latest_intelligence(
    *,
    symbol: str,
    file_path: str,
    selected_at: datetime,
    current_live: bool,
) -> dict[str, Any] | None:
    rows = [
        row
        for row in JsonlCryptoIntelligenceStore(file_path).read_all()
        if str(row.get("symbol", "")).upper() == symbol
    ]
    if not rows:
        return None
    rows.sort(key=lambda row: datetime.fromisoformat(str(row["captured_at"])))
    if current_live:
        return rows[-1]
    cutoff = selected_at + timedelta(seconds=90)
    eligible = [
        row
        for row in rows
        if datetime.fromisoformat(str(row["captured_at"])) <= cutoff
    ]
    return eligible[-1] if eligible else None


def _market_data_used(
    candle: OhlcCandle,
    intelligence: dict[str, Any] | None,
) -> dict[str, Any]:
    features = intelligence.get("features", {}) if intelligence else {}
    return {
        "candle_source": "data/delta_crypto_mark_candles.jsonl",
        "candle_timestamp": candle.interval_start.isoformat(),
        "candle_open": float(candle.open),
        "candle_high": float(candle.high),
        "candle_low": float(candle.low),
        "candle_close": float(candle.close),
        "candle_vwap": float(candle.vwap),
        "intelligence_source": (
            "data/delta_intelligence_observations.jsonl"
            if intelligence
            else "unavailable"
        ),
        "intelligence_timestamp": intelligence.get("captured_at") if intelligence else None,
        "mark_price": _float_or_none(features.get("mark_price")),
        "funding_rate": _float_or_none(features.get("funding_rate")),
        "top15_depth_available": bool(features.get("top15_depth_available")),
        "top15_depth_imbalance": _float_or_none(features.get("top15_depth_imbalance")),
        "best_bid": _float_or_none(features.get("best_bid")),
        "best_ask": _float_or_none(features.get("best_ask")),
    }


def _decision_gate_explanations(
    rejected_reasons: list[str],
    *,
    features,
    profile_score: StrategyProfileScore,
    builder_preview: dict[str, Any] | None = None,
) -> dict[str, str]:
    explanations = {}
    for reason in rejected_reasons:
        if reason == "No executable crypto paper leg was generated.":
            explanations[reason] = (
                "The decision layer did not create a BUY/SELL leg. In trend-only mode this "
                "should disappear when a selected trend rule has bullish or bearish direction."
            )
        elif "Strategy profile trend gate did not pass" in reason:
            detail = "; ".join(profile_score.reasons)
            explanations[reason] = (
                "One or more selected Strategy Profile trend rules failed or were "
                f"unavailable. Profile details: {detail}"
            )
        elif reason == "Strategy Builder gate did not pass." and builder_preview:
            explanations[reason] = (
                "The selected Strategy Builder definition blocked the setup. "
                "Reasons: " + "; ".join(builder_preview.get("reasons") or [])
            )
        elif reason == "Strategy Builder produced no directional signal." and builder_preview:
            explanations[reason] = (
                "The selected Strategy Builder definition did not produce bullish "
                f"or bearish direction. Builder decision={builder_preview.get('decision')}."
            )
    return explanations


def _default_builder_file(profile_file: str) -> str:
    profile_path = Path(profile_file)
    return str(profile_path.parent / "strategy_builder" / "strategies.json")


def _findings(report: dict[str, Any]) -> list[str]:
    findings = []
    vwap = report["vwap_check"]
    score = report["strategy_profile"]["score"]
    paper = report["paper_signal"]
    validation = report.get("audit_validation", {})
    if validation.get("status") == "fail":
        findings.append("Audit validation failed; review failed reference checks before trusting the paper-signal result.")
    if vwap["status"] == "not_applicable":
        findings.append("Active Strategy Profile has no VWAP rule, so no VWAP reference check was requested.")
    elif vwap["status"] == "agent_value_unavailable":
        findings.append("Active Strategy Profile has a VWAP rule, but the agent had no completed candle for that timeframe.")
    elif vwap["status"] == "reference_not_provided":
        findings.append("No external/reference VWAP was supplied, so VWAP accuracy was not independently validated.")
    elif vwap["status"] == "fail":
        findings.append("Agent VWAP differs from the supplied trusted reference beyond tolerance.")
    else:
        findings.append("Agent VWAP matches the supplied trusted reference within tolerance.")
    if not score["passed"]:
        findings.append("Strategy profile gate blocked the setup before risk approval.")
    builder = report.get("strategy_builder") or {}
    builder_preview = builder.get("preview") or {}
    if builder.get("enabled") and not builder_preview.get("passed", False):
        findings.append("Selected Strategy Builder gate blocked the setup before risk approval.")
    if paper["rejected_reasons"]:
        findings.append("Paper order was not generated because one or more recommendation/risk gates rejected it.")
    else:
        findings.append("Paper order would be generated by this isolated audit path.")
    findings.append("Funding and spread were not used as audit rejection gates; they remain visible as market context.")
    return findings


def _audit_validation(report: dict[str, Any]) -> dict[str, Any]:
    failed_reference_checks = [
        _reference_failure(item)
        for item in report["indicator_reference_checks"]
        if item.get("status") in {"fail", "agent_value_unavailable"}
    ]
    warnings = []
    for item in report["indicator_reference_checks"]:
        if item.get("status") == "reference_not_provided":
            warnings.append(
                "{timeframe} {indicator} has no trusted reference value; "
                "agent indicator accuracy was not independently checked.".format(
                    **item
                )
            )
        elif item.get("status") == "not_reference_checked":
            warnings.append(
                "{timeframe} {indicator} has no manual reference checker yet; "
                "only Strategy Profile scoring was evaluated.".format(**item)
            )
    status = "fail" if failed_reference_checks else "pass"
    return {
        "status": status,
        "failed_reference_checks": failed_reference_checks,
        "warnings": warnings,
    }


def _reference_failure(item: dict[str, Any]) -> dict[str, Any]:
    if item.get("status") == "agent_value_unavailable":
        reason = (
            "Agent did not have a completed {timeframe} candle for {indicator}; "
            "strategy rule could not be independently validated."
        ).format(**item)
    else:
        reason = (
            "Agent {indicator} {agent_value} vs reference {reference_value}; "
            "diff {difference_pct}% is above tolerance {tolerance_pct}%."
        ).format(**item)
    return {
        "rule_id": item.get("rule_id"),
        "timeframe": item.get("timeframe"),
        "indicator": item.get("indicator"),
        "agent_value": item.get("agent_value"),
        "reference_value": item.get("reference_value"),
        "difference_pct": item.get("difference_pct"),
        "tolerance_pct": item.get("tolerance_pct"),
        "reason": reason,
    }


def _timeframe_framework(features) -> dict[str, dict[str, Any]]:
    values = {
        "1m": features.price_vs_vwap_pct,
        "5m": features.technical_5m.price_vs_vwap_pct,
        "15m": features.technical_15m.price_vs_vwap_pct,
    }
    return {
        timeframe: {
            "vwap_available": value is not None,
            "price_vs_vwap_pct": round(float(value), 6) if value is not None else None,
            "direction": (
                "bullish"
                if value is not None and value > 0
                else "bearish"
                if value is not None and value < 0
                else "neutral"
                if value == 0
                else "unavailable"
            ),
        }
        for timeframe, value in values.items()
    }


def _json_ready(value: Any) -> Any:
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, datetime):
        return value.isoformat()
    if is_dataclass(value):
        return _json_ready(asdict(value))
    if isinstance(value, dict):
        return {str(key): _json_ready(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_json_ready(item) for item in value]
    if isinstance(value, tuple):
        return [_json_ready(item) for item in value]
    return value


def _float_or_none(value: Any) -> float | None:
    try:
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None
