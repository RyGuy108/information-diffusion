from datetime import UTC, datetime
from pathlib import Path

import pytest

from information_diffusion.lead_lag import LeadLagSpec
from information_diffusion.research_pipeline import (
    ResearchConfig,
    evaluate_final_test,
    fit_development_research,
    load_frozen_bundle,
)
from information_diffusion.splits import SplitPolicy
from information_diffusion.synthetic import write_research_fixture


def config() -> ResearchConfig:
    return ResearchConfig(
        split_policy=SplitPolicy(
            train_end=datetime(2021, 1, 1, tzinfo=UTC),
            validation_end=datetime(2021, 7, 1, tzinfo=UTC),
            test_end=datetime(2021, 11, 1, tzinfo=UTC),
            maximum_horizon_ms=5000,
        ),
        lead_lag_spec=LeadLagSpec(
            rate_instrument="ZT_SYNTH",
            target_instrument="ES_SYNTH",
        ),
        minimum_controls=5,
        minimum_training_events=8,
        bootstrap_repetitions=200,
        random_seed=17,
    )


def test_development_and_gated_test_workflows_are_deterministic(tmp_path: Path) -> None:
    inputs = write_research_fixture(tmp_path / "inputs")
    output = tmp_path / "development"

    first = fit_development_research(
        inputs["development_event_returns"],
        inputs["control_returns"],
        output,
        config(),
    )
    first_bundle = (output / "frozen_model.json").read_bytes()
    second = fit_development_research(
        inputs["development_event_returns"],
        inputs["control_returns"],
        output,
        config(),
    )

    assert first == second
    assert (output / "frozen_model.json").read_bytes() == first_bundle
    assert first["counts"] == {
        "control_returns": 24,
        "development_events": 18,
        "event_return_rows": 54,
        "lead_lag_rows": 18,
    }
    assert first["test_split_accessed"] is False
    bundle = load_frozen_bundle(output / "frozen_model.json")
    assert bundle.lead_lag_model.training_event_count == 12
    assert (
        bundle.development_event_returns_sha256
        == first["inputs"]["event_returns"]["sha256"]
    )
    assert bundle.control_returns_sha256 == first["inputs"]["control_returns"]["sha256"]

    with pytest.raises(ValueError, match="requires acknowledge"):
        evaluate_final_test(
            inputs["final_test_event_returns"],
            output / "frozen_model.json",
            tmp_path / "test_report.json",
            acknowledge_test_access=False,
        )

    report = evaluate_final_test(
        inputs["final_test_event_returns"],
        output / "frozen_model.json",
        tmp_path / "test_report.json",
        acknowledge_test_access=True,
    )
    assert report["test_split_accessed"] is True
    assert report["lead_lag_evaluation"]["event_count"] == 4
    with pytest.raises(ValueError, match="will not be overwritten"):
        evaluate_final_test(
            inputs["final_test_event_returns"],
            output / "frozen_model.json",
            tmp_path / "test_report.json",
            acknowledge_test_access=True,
        )


def test_development_fit_rejects_test_rows(tmp_path: Path) -> None:
    inputs = write_research_fixture(tmp_path / "inputs")

    with pytest.raises(ValueError, match="only train/validation"):
        fit_development_research(
            inputs["final_test_event_returns"],
            inputs["control_returns"],
            tmp_path / "invalid-output",
            config(),
        )
