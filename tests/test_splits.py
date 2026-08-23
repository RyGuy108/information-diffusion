from datetime import UTC, datetime, timedelta

import pytest

from information_diffusion.splits import SplitPolicy


def make_policy() -> SplitPolicy:
    return SplitPolicy(
        train_end=datetime(2021, 1, 1, tzinfo=UTC),
        validation_end=datetime(2022, 1, 1, tzinfo=UTC),
        test_end=datetime(2023, 1, 1, tzinfo=UTC),
        maximum_horizon_ms=60_000,
    )


def test_split_policy_assigns_chronologically() -> None:
    policy = make_policy()

    assert policy.assign_timestamp(datetime(2020, 6, 1, tzinfo=UTC)) == "train"
    assert policy.assign_timestamp(datetime(2021, 6, 1, tzinfo=UTC)) == "validation"
    assert policy.assign_timestamp(datetime(2022, 6, 1, tzinfo=UTC)) == "test"
    assert policy.assign_timestamp(datetime(2023, 1, 1, tzinfo=UTC)) == "out_of_range"


def test_split_policy_purges_event_whose_horizon_crosses_boundary() -> None:
    policy = make_policy()

    released_at = policy.train_end - timedelta(milliseconds=30_000)

    assert policy.assign_timestamp(released_at) == "purged"


def test_split_policy_rejects_non_utc_cutoff() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        SplitPolicy(
            train_end=datetime(2021, 1, 1),
            validation_end=datetime(2022, 1, 1, tzinfo=UTC),
            test_end=datetime(2023, 1, 1, tzinfo=UTC),
            maximum_horizon_ms=60_000,
        )

