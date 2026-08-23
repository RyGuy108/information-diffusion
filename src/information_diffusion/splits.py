"""Chronological event splitting with explicit horizon purging."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from information_diffusion.domain import Event

SplitName = Literal["train", "validation", "test", "purged", "out_of_range"]


def _require_utc(value: datetime, *, field: str) -> None:
    if not isinstance(value, datetime):
        raise ValueError(f"{field} must be a datetime")
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    if value.utcoffset().total_seconds() != 0:
        raise ValueError(f"{field} must be normalized to UTC")


@dataclass(frozen=True, slots=True)
class SplitPolicy:
    """Frozen train/validation/test boundaries and maximum outcome horizon."""

    train_end: datetime
    validation_end: datetime
    test_end: datetime
    maximum_horizon_ms: int

    def __post_init__(self) -> None:
        for field in ("train_end", "validation_end", "test_end"):
            _require_utc(getattr(self, field), field=field)
        if not self.train_end < self.validation_end < self.test_end:
            raise ValueError("split cutoffs must be strictly increasing")
        if (
            isinstance(self.maximum_horizon_ms, bool)
            or not isinstance(self.maximum_horizon_ms, int)
            or self.maximum_horizon_ms < 0
        ):
            raise ValueError("maximum_horizon_ms must be a non-negative integer")

    def assign_timestamp(self, released_at: datetime) -> SplitName:
        """Assign one event, purging a window that crosses a fold boundary."""

        _require_utc(released_at, field="released_at")
        window_end = released_at + timedelta(milliseconds=self.maximum_horizon_ms)
        if released_at < self.train_end:
            return "train" if window_end <= self.train_end else "purged"
        if released_at < self.validation_end:
            return "validation" if window_end <= self.validation_end else "purged"
        if released_at < self.test_end:
            return "test" if window_end <= self.test_end else "purged"
        return "out_of_range"

    def assign_event(self, event: Event) -> SplitName:
        return self.assign_timestamp(event.released_at)
