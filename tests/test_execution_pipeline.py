from datetime import UTC, datetime
from pathlib import Path

import pytest

from information_diffusion.execution import ExecutionConfig, InstrumentExecutionSpec
from information_diffusion.execution_pipeline import (
    SimulationConfig,
    generate_validation_predictions,
    run_validation_simulation,
)
from information_diffusion.lead_lag import LeadLagSpec
from information_diffusion.research_pipeline import ResearchConfig, fit_development_research
from information_diffusion.splits import SplitPolicy
from information_diffusion.synthetic import write_execution_fixture, write_research_fixture


def research_config() -> ResearchConfig:
    return ResearchConfig(
        split_policy=SplitPolicy(
            train_end=datetime(2021, 1, 1, tzinfo=UTC),
            validation_end=datetime(2021, 7, 1, tzinfo=UTC),
            test_end=datetime(2021, 11, 1, tzinfo=UTC),
            maximum_horizon_ms=5000,
        ),
        lead_lag_spec=LeadLagSpec("ZT_SYNTH", "ES_SYNTH"),
        bootstrap_repetitions=100,
        random_seed=5,
    )


def simulation_config() -> SimulationConfig:
    return SimulationConfig(
        instrument=InstrumentExecutionSpec(
            instrument="ES_SYNTH",
            tick_size=0.25,
            contract_multiplier=50.0,
            fee_per_contract_per_side=1.25,
        ),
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
        sensitivity_order_latencies_us=(100, 500, 1_000),
        sensitivity_slippage_ticks=(0.0, 0.25, 0.5),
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
    execution_quotes = write_execution_fixture(
        inputs["development_event_returns"], tmp_path / "execution_quotes.csv"
    )
    return inputs, development / "frozen_model.json", execution_quotes


def test_validation_simulation_is_deterministic_and_never_accesses_test(tmp_path: Path) -> None:
    inputs, model, execution_quotes = prepare(tmp_path)
    output = tmp_path / "simulation"

    first = run_validation_simulation(
        inputs["development_event_returns"],
        model,
        execution_quotes,
        output,
        simulation_config(),
    )
    first_report = (output / "execution_report.json").read_bytes()
    second = run_validation_simulation(
        inputs["development_event_returns"],
        model,
        execution_quotes,
        output,
        simulation_config(),
    )

    assert first == second
    assert (output / "execution_report.json").read_bytes() == first_report
    assert first["counts"] == {"execution_quotes": 54, "predictions": 6}
    assert first["test_split_accessed"] is False


def test_predictions_have_explicit_assumed_availability_time(tmp_path: Path) -> None:
    inputs, model, _ = prepare(tmp_path)

    predictions = generate_validation_predictions(
        inputs["development_event_returns"],
        model,
        assumed_feature_receive_latency_us=1_000,
    )

    assert len(predictions) == 6
    assert (
        predictions[0].signal_available_at - predictions[0].released_at
    ).total_seconds() == pytest.approx(0.251)


def test_prediction_generation_rejects_dataset_substitution(tmp_path: Path) -> None:
    inputs, model, _ = prepare(tmp_path)

    with pytest.raises(ValueError, match="does not match"):
        generate_validation_predictions(
            inputs["final_test_event_returns"],
            model,
            assumed_feature_receive_latency_us=1_000,
        )
