from datetime import UTC, datetime
from decimal import Decimal

import pytest

from information_diffusion.event_study import (
    FinalTestAccessError,
    calculate_abnormal_returns,
    fit_normal_return_model,
    run_event_study,
)
from information_diffusion.research_data import ControlReturn, EventReturn
from information_diffusion.splits import SplitPolicy


def policy() -> SplitPolicy:
    return SplitPolicy(
        train_end=datetime(2021, 1, 1, tzinfo=UTC),
        validation_end=datetime(2022, 1, 1, tzinfo=UTC),
        test_end=datetime(2023, 1, 1, tzinfo=UTC),
        maximum_horizon_ms=5000,
    )


def controls() -> tuple[ControlReturn, ...]:
    return tuple(
        ControlReturn(
            control_id=f"control-{index}",
            observed_at=datetime(2020, 1, index + 1, 14, 30, tzinfo=UTC),
            instrument="ES",
            horizon_ms=250,
            log_return=value,
        )
        for index, value in enumerate((-0.001, 0.0, 0.001, 0.002))
    )


def event(event_id: str, released_at: datetime, value: float) -> EventReturn:
    return EventReturn(
        event_id=event_id,
        released_at=released_at,
        actual=Decimal("3.1"),
        consensus=Decimal("3.0"),
        unit="percent_yoy",
        instrument="ES",
        horizon_ms=250,
        log_return=value,
    )


def test_normal_return_model_uses_only_controls_before_cutoff() -> None:
    observations = controls() + (
        ControlReturn(
            control_id="future",
            observed_at=datetime(2021, 2, 1, tzinfo=UTC),
            instrument="ES",
            horizon_ms=250,
            log_return=1.0,
        ),
    )

    model = fit_normal_return_model(
        observations,
        fit_before=policy().train_end,
        minimum_controls=3,
    )

    assert model.expected("ES", 250) == pytest.approx(0.0005)
    assert model.cells[0].control_count == 4


def test_event_study_is_deterministic_and_excludes_test_by_default() -> None:
    normal_model = fit_normal_return_model(
        controls(), fit_before=policy().train_end, minimum_controls=3
    )
    events = (
        event("train-1", datetime(2020, 6, 1, tzinfo=UTC), 0.0015),
        event("train-2", datetime(2020, 7, 1, tzinfo=UTC), 0.0025),
        event("validation-1", datetime(2021, 6, 1, tzinfo=UTC), 0.0035),
        event("validation-2", datetime(2021, 7, 1, tzinfo=UTC), 0.0045),
        event("test-1", datetime(2022, 6, 1, tzinfo=UTC), 9.0),
    )
    abnormal = calculate_abnormal_returns(events, normal_model)

    first = run_event_study(abnormal, policy(), bootstrap_repetitions=200, random_seed=7)
    second = run_event_study(abnormal, policy(), bootstrap_repetitions=200, random_seed=7)

    assert first == second
    assert {estimate.split for estimate in first} == {"train", "validation"}
    train = next(estimate for estimate in first if estimate.split == "train")
    assert train.mean_abnormal_return == pytest.approx(0.0015)
    assert train.event_count == 2
    assert train.confidence_interval_95 is not None


def test_event_study_requires_explicit_test_access() -> None:
    normal_model = fit_normal_return_model(
        controls(), fit_before=policy().train_end, minimum_controls=3
    )
    abnormal = calculate_abnormal_returns(
        [event("test", datetime(2022, 6, 1, tzinfo=UTC), 0.01)], normal_model
    )

    with pytest.raises(FinalTestAccessError):
        run_event_study(abnormal, policy(), included_splits=("test",))

    estimates = run_event_study(
        abnormal,
        policy(),
        included_splits=("test",),
        allow_test=True,
        bootstrap_repetitions=100,
    )
    assert estimates[0].split == "test"


def test_abnormal_return_requires_fitted_control_cell() -> None:
    model = fit_normal_return_model(
        controls(), fit_before=policy().train_end, minimum_controls=3
    )
    missing = EventReturn(
        event_id="missing",
        released_at=datetime(2020, 6, 1, tzinfo=UTC),
        actual=Decimal("3.1"),
        consensus=Decimal("3.0"),
        unit="percent_yoy",
        instrument="ZT",
        horizon_ms=250,
        log_return=0.0,
    )

    with pytest.raises(ValueError, match="no normal-return cell"):
        calculate_abnormal_returns([missing], model)
