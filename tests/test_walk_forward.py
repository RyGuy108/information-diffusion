import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from information_diffusion.execution import ExecutionConfig, InstrumentExecutionSpec
from information_diffusion.execution_pipeline import SimulationConfig
from information_diffusion.lead_lag import LeadLagSpec
from information_diffusion.research_pipeline import ResearchConfig, fit_development_research
from information_diffusion.splits import SplitPolicy
from information_diffusion.synthetic import write_execution_fixture, write_research_fixture
from information_diffusion.walk_forward import (
    generate_walk_forward_validation_predictions,
    run_walk_forward_validation_simulation,
)


def research_config() -> ResearchConfig:
    return ResearchConfig(
        split_policy=SplitPolicy(
            train_end=datetime(2021, 1, 1, tzinfo=UTC),
            validation_end=datetime(2021, 7, 1, tzinfo=UTC),
            test_end=datetime(2021, 11, 1, tzinfo=UTC),
            maximum_horizon_ms=5_000,
        ),
        lead_lag_spec=LeadLagSpec("ZT_SYNTH", "ES_SYNTH"),
        bootstrap_repetitions=100,
        random_seed=11,
    )


def simulation_config() -> SimulationConfig:
    return SimulationConfig(
        instrument=InstrumentExecutionSpec("ES_SYNTH", 0.25, 50.0, 1.25),
        execution=ExecutionConfig(
            computation_latency_us=100,
            order_latency_us=500,
            observed_quote_max_age_us=2_000,
            max_contracts=2,
            max_displayed_participation=0.1,
            max_gross_notional=500_000.0,
            maximum_cumulative_loss=1_000.0,
            slippage_ticks_per_side=0.25,
            depth_penalty_ticks=2.0,
            edge_buffer_ticks=0.0,
        ),
        assumed_feature_receive_latency_us=1_000,
        sensitivity_order_latencies_us=(100, 500),
        sensitivity_slippage_ticks=(0.0, 0.25),
    )


def prepare(tmp_path: Path) -> tuple[dict[str, Path], Path, Path]:
    inputs = write_research_fixture(tmp_path / "inputs")
    development = tmp_path / "development"
    fit_development_research(
        inputs["development_event_returns"],
        inputs["control_returns"],
        development,
        research_config(),
    )
    quotes = write_execution_fixture(
        inputs["development_event_returns"], tmp_path / "execution_quotes.csv"
    )
    return inputs, development / "frozen_model.json", quotes


def test_walk_forward_refits_expand_without_accessing_test(tmp_path: Path) -> None:
    inputs, model, quotes = prepare(tmp_path)
    output = tmp_path / "walk-forward"

    first = run_walk_forward_validation_simulation(
        inputs["development_event_returns"],
        inputs["control_returns"],
        model,
        quotes,
        output,
        simulation_config(),
    )
    first_report = (output / "walk_forward_report.json").read_bytes()
    second = run_walk_forward_validation_simulation(
        inputs["development_event_returns"],
        inputs["control_returns"],
        model,
        quotes,
        output,
        simulation_config(),
    )

    assert first == second
    assert (output / "walk_forward_report.json").read_bytes() == first_report
    assert first["counts"] == {"execution_quotes": 54, "folds": 6, "predictions": 6}
    assert first["test_split_accessed"] is False
    fold_records = [
        json.loads(line)
        for line in (output / "walk_forward_models.jsonl").read_text().splitlines()
    ]
    assert [record["lead_lag_model"]["training_event_count"] for record in fold_records] == [
        12,
        13,
        14,
        15,
        16,
        17,
    ]


def test_walk_forward_rejects_control_dataset_substitution(tmp_path: Path) -> None:
    inputs, model, _ = prepare(tmp_path)

    with pytest.raises(ValueError, match="control-return input does not match"):
        generate_walk_forward_validation_predictions(
            inputs["development_event_returns"],
            inputs["final_test_event_returns"],
            model,
            assumed_feature_receive_latency_us=1_000,
        )
