from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass
from datetime import datetime
import json
from pathlib import Path

from trading_ai.data_engine.feature_engine import FeatureEngine
from trading_ai.data_engine.indian_market_data import JsonlOptionChainStore
from trading_ai.models import Bias, MarketContext, MarketSnapshot
from trading_ai.risk_engine.gate import RiskGate
from trading_ai.strategy_profile import StrategyProfileStore, evaluate_strategy_profile


@dataclass(frozen=True)
class HistoricalScenarioReplayReport:
    report_file: str
    scenarios: int
    approved: int
    rejected: int
    directional_scenarios: int
    directional_accuracy: float | None
    coverage_pct: float


def replay_historical_scenarios(
    *,
    option_chain_file: str,
    training_dataset_file: str,
    report_file: str,
) -> HistoricalScenarioReplayReport:
    labels = _labels(training_dataset_file)
    captures = _nearest_expiry_captures(option_chain_file)
    risk_gate = RiskGate()
    feature_engine = FeatureEngine()
    strategy_profile = StrategyProfileStore().active_profile("nse")
    previous_spot: dict[str, float] = {}
    scenarios = []
    for capture in captures:
        chain = capture.snapshot
        symbol = chain.underlying
        date_key = capture.captured_at.date().isoformat()
        prior = previous_spot.get(symbol)
        previous_spot[symbol] = chain.spot_price
        if prior is None or chain.spot_price <= 0:
            continue
        context = _context(capture.captured_at, chain, prior)
        features = feature_engine.build(context)
        profile_score = evaluate_strategy_profile(strategy_profile, features)
        direction = (
            Bias.BULLISH
            if profile_score.passed and profile_score.direction == "bullish"
            else Bias.BEARISH
            if profile_score.passed and profile_score.direction == "bearish"
            else Bias.NO_TRADE
        )
        approved = risk_gate.evaluate(
            _strategy_recommendation(context, direction, profile_score)
        )
        label = labels.get((symbol, date_key))
        prediction = (
            "up"
            if approved.direction == Bias.BULLISH
            else "down"
            if approved.direction == Bias.BEARISH
            else "abstain"
        )
        actual = label.get("future_direction") if label else None
        directional = prediction != "abstain" and actual is not None
        scenarios.append(
            {
                "observation_date": date_key,
                "symbol": symbol,
                "expiry": chain.expiry,
                "data_fidelity": "eod_prior_close_proxy",
                "market_regime": label.get("market_regime") if label else None,
                "strategy": approved.strategy.value,
                "direction": approved.direction.value,
                "confidence": approved.confidence,
                "approved": approved.approved,
                "rejected_reasons": approved.rejected_reasons,
                "prediction": prediction,
                "actual_future_direction": actual,
                "directional_scored": directional,
                "directional_correct": directional and prediction == actual,
                "strategy_profile_score": profile_score.to_dict(),
                "features": {
                    "prior_close_proxy": prior,
                    "spot_close": chain.spot_price,
                    "momentum_pct": features.momentum_pct,
                    "range_pct": features.intraday_range_pct,
                    "pcr": features.pcr,
                    "iv_available": features.option_iv_available,
                    "india_vix": features.india_vix,
                },
            }
        )
    directional_rows = [row for row in scenarios if row["directional_scored"]]
    by_regime = {
        regime: _scenario_summary(
            [row for row in scenarios if (row["market_regime"] or "unknown") == regime]
        )
        for regime in sorted({row["market_regime"] or "unknown" for row in scenarios})
    }
    payload = {
        "schema_version": 2,
        "created_at": datetime.now().isoformat(),
        "policy": "read-only historical scenario replay; no journal, positions, broker, or execution",
        "data_fidelity": {
            "level": "eod_prior_close_proxy",
            "limitation": (
                "NSE UDiFF index option data provides EOD spot and chain state, "
                "not intraday index OHLC/VWAP or historical IV/VIX."
            ),
        },
        "summary": _scenario_summary(scenarios),
        "by_regime": by_regime,
        "strategy_counts": dict(Counter(row["strategy"] for row in scenarios)),
        "rejection_counts": dict(
            Counter(reason for row in scenarios for reason in row["rejected_reasons"])
        ),
        "scenarios": scenarios,
        "decision_influence": False,
        "execution_enabled": False,
    }
    path = Path(report_file)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    directional_accuracy = (
        round(sum(row["directional_correct"] for row in directional_rows) / len(directional_rows) * 100, 4)
        if directional_rows
        else None
    )
    return HistoricalScenarioReplayReport(
        report_file=report_file,
        scenarios=len(scenarios),
        approved=sum(row["approved"] for row in scenarios),
        rejected=sum(not row["approved"] for row in scenarios),
        directional_scenarios=len(directional_rows),
        directional_accuracy=directional_accuracy,
        coverage_pct=round(len(directional_rows) / len(scenarios) * 100, 4) if scenarios else 0.0,
    )


def _strategy_recommendation(
    context: MarketContext,
    direction: Bias,
    profile_score,
):
    from trading_ai.models import RiskLevel, Strategy, TradeLeg, TradeRecommendation

    legs = []
    if direction in {Bias.BULLISH, Bias.BEARISH}:
        legs = [
            TradeLeg(
                symbol=context.snapshot.symbol,
                side="BUY" if direction == Bias.BULLISH else "SELL",
                quantity=1,
                entry_price=context.snapshot.last_price,
            )
        ]
    return TradeRecommendation(
        symbol=context.snapshot.symbol,
        strategy=Strategy.FUTURES_MOMENTUM if legs else Strategy.NO_TRADE,
        direction=direction,
        legs=legs,
        confidence=float(profile_score.score),
        risk_level=RiskLevel.LOW_MODERATE,
        position_size=float(context.snapshot.last_price if legs else 0.0),
        reasons=list(profile_score.reasons),
        agent_consensus={"strategy_profile": profile_score.direction},
        approved=bool(legs),
        rejected_reasons=[] if legs else ["Strategy profile did not pass."],
    )


def _context(timestamp, chain, prior: float) -> MarketContext:
    current = chain.spot_price
    return MarketContext(
        snapshot=MarketSnapshot(
            symbol=chain.underlying,
            timestamp=timestamp,
            last_price=current,
            open=prior,
            high=max(prior, current),
            low=min(prior, current),
            close=current,
            volume=sum(chain.call_volume.values()) + sum(chain.put_volume.values()),
            vwap=prior,
            oi=sum(chain.call_oi.values()) + sum(chain.put_oi.values()),
            iv=0.0,
            india_vix=0.0,
            regime_hint="eod_prior_close_proxy",
        ),
        option_chain=chain,
    )


def _nearest_expiry_captures(file_path: str) -> list:
    nearest = {}
    for capture in JsonlOptionChainStore(file_path).read_all():
        key = (capture.snapshot.underlying, capture.captured_at.date())
        previous = nearest.get(key)
        if previous is None or capture.snapshot.expiry < previous.snapshot.expiry:
            nearest[key] = capture
    return sorted(nearest.values(), key=lambda row: (row.captured_at, row.snapshot.underlying))


def _labels(file_path: str) -> dict[tuple[str, str], dict]:
    path = Path(file_path)
    if not path.exists():
        return {}
    return {
        (row["symbol"], row["observation_date"]): row
        for row in (
            json.loads(line)
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        )
        if row.get("asset_type") == "index_derivative"
    }


def _scenario_summary(rows: list[dict]) -> dict:
    directional = [row for row in rows if row["directional_scored"]]
    return {
        "scenarios": len(rows),
        "approved": sum(row["approved"] for row in rows),
        "rejected": sum(not row["approved"] for row in rows),
        "directional_scenarios": len(directional),
        "coverage_pct": round(len(directional) / len(rows) * 100, 4) if rows else 0.0,
        "directional_accuracy": (
            round(sum(row["directional_correct"] for row in directional) / len(directional) * 100, 4)
            if directional
            else None
        ),
    }
