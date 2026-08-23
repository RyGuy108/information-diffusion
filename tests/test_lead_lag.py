from datetime import UTC, datetime, timedelta

import pytest

from information_diffusion.event_study import FinalTestAccessError
from information_diffusion.lead_lag import (
    LeadLagRow,
    LeadLagSpec,
    benjamini_hochberg,
    evaluate_lead_lag_model,
    fit_lead_lag_model,
)


def rows() -> tuple[LeadLagRow, ...]:
    observations: list[LeadLagRow] = []
    start = datetime(2018, 1, 1, tzinfo=UTC)
    split_sizes = (("train", 14), ("validation", 5), ("test", 4))
    index = 0
    for split, count in split_sizes:
        for _ in range(count):
            surprise = (((index * 7) % 13) - 6) / 3
            early_rate = 0.003 * surprise + 0.0007 * ((index % 4) - 1.5)
            early_target = -0.001 * surprise + 0.0005 * ((index % 5) - 2)
            noise = 0.00005 * (((index * 3) % 5) - 2)
            late_target = 0.45 * early_rate + 0.20 * early_target - 0.0004 * surprise + noise
            observations.append(
                LeadLagRow(
                    event_id=f"event-{index:02d}",
                    released_at=start + timedelta(days=30 * index),
                    split=split,  # type: ignore[arg-type]
                    surprise=surprise,
                    early_rate_return=early_rate,
                    early_target_return=early_target,
                    late_target_return=late_target,
                )
            )
            index += 1
    return tuple(observations)


def test_lead_lag_fit_uses_training_rows_and_evaluates_validation() -> None:
    spec = LeadLagSpec(rate_instrument="ZT", target_instrument="ES")

    model = fit_lead_lag_model(rows(), spec)
    validation = evaluate_lead_lag_model(model, rows())

    assert model.training_event_count == 14
    assert model.coefficients[1] == pytest.approx(0.45, abs=0.08)
    assert validation.split == "validation"
    assert validation.event_count == 5
    assert validation.rmse < validation.baseline_rmse


def test_final_test_evaluation_requires_explicit_gate() -> None:
    model = fit_lead_lag_model(rows(), LeadLagSpec("ZT", "ES"))

    with pytest.raises(FinalTestAccessError):
        evaluate_lead_lag_model(model, rows(), split="test")

    result = evaluate_lead_lag_model(model, rows(), split="test", allow_test=True)
    assert result.event_count == 4


def test_rank_deficient_training_data_is_rejected() -> None:
    deficient = tuple(
        LeadLagRow(
            event_id=f"event-{index}",
            released_at=datetime(2020, 1, 1, tzinfo=UTC) + timedelta(days=index),
            split="train",
            surprise=float(index),
            early_rate_return=float(index),
            early_target_return=float(index),
            late_target_return=float(index),
        )
        for index in range(10)
    )

    with pytest.raises(ValueError, match="rank deficient"):
        fit_lead_lag_model(deficient, LeadLagSpec("ZT", "ES"))


def test_benjamini_hochberg_controls_exploratory_tests() -> None:
    results = {
        result.name: result
        for result in benjamini_hochberg({"lag-a": 0.01, "lag-b": 0.04, "lag-c": 0.20})
    }

    assert results["lag-a"].adjusted_pvalue == pytest.approx(0.03)
    assert results["lag-a"].reject is True
    assert results["lag-b"].adjusted_pvalue == pytest.approx(0.06)
    assert results["lag-b"].reject is False

