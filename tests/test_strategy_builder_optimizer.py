from trading_ai.strategy_builder.optimizer import (
    _frozen_hypotheses,
    indicator_coverage_audit,
    optimization_rule_catalog,
)
from trading_ai.strategy_builder.schema import validate_strategy_definition
from trading_ai.strategy_builder.optimizer import _strategy_definition
from trading_ai.strategy_builder.price_optimizer import (
    _baseline_risk,
    _definition as _price_definition,
    _entry_recipes,
    _signal_recipes,
    price_rule_catalog,
)


def test_optimizer_catalog_covers_completed_candle_indicator_families() -> None:
    audit = indicator_coverage_audit()

    assert "ema_fast_slow" in audit["searched_from_candles"]
    assert "orderbook_imbalance" in audit["not_candle_backtestable"]
    assert "funding_rate" in audit["not_candle_backtestable"]
    assert "open_interest_change" in audit["not_candle_backtestable"]


def test_generated_optimizer_strategy_is_valid_and_paper_only() -> None:
    catalog = optimization_rule_catalog("1h")
    definition = _strategy_definition(
        "candidate", "Candidate", "1h", ["ema", "supertrend"], 100,
        [("adx", ">=", 20)], 750, 500, catalog=catalog,
    )

    assert validate_strategy_definition(definition)["id"] == "candidate"
    assert definition["execution"] == {"mode": "paper", "live_enabled": False}
    assert [group["stage"] for group in definition["condition_groups"]] == ["entry", "filter"]


def test_research_search_space_is_small_and_frozen() -> None:
    hypotheses = _frozen_hypotheses()

    assert len(hypotheses) == 8
    assert {row[0] for row in hypotheses} == {
        "h1_variable_ma",
        "h2_filtered_ma",
        "h3_confirmed_trend",
        "h4_breakout_trend",
    }


def test_every_price_optimizer_signal_definition_validates() -> None:
    catalog = price_rule_catalog("15m")

    for primary, confirmation, adx, score in _signal_recipes(catalog):
        rule_ids = [primary] + ([confirmation] if confirmation else [])
        definition = _price_definition(
            "15m",
            rule_ids,
            minimum_score=score,
            adx_threshold=adx,
            entry=_entry_recipes()[0],
            risk=_baseline_risk(),
            exit_parameters={},
            catalog=catalog,
        )
        validate_strategy_definition(definition)
