"""Control-adjusted event studies with event-level uncertainty."""

from __future__ import annotations

import hashlib
import itertools
import random
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from math import isfinite, sqrt
from statistics import mean, median, stdev
from typing import Any

from information_diffusion.domain import format_timestamp
from information_diffusion.research_data import ControlReturn, EventReturn
from information_diffusion.splits import SplitName, SplitPolicy


class FinalTestAccessError(ValueError):
    """A caller attempted to inspect the final test split without an explicit gate."""


@dataclass(frozen=True, slots=True)
class NormalReturnCell:
    instrument: str
    horizon_ms: int
    expected_log_return: float
    control_count: int

    def __post_init__(self) -> None:
        if not self.instrument:
            raise ValueError("normal-return instrument must be non-empty")
        if (
            isinstance(self.horizon_ms, bool)
            or not isinstance(self.horizon_ms, int)
            or self.horizon_ms < 0
        ):
            raise ValueError("normal-return horizon_ms must be a non-negative integer")
        if not isfinite(self.expected_log_return):
            raise ValueError("expected_log_return must be finite")
        if (
            isinstance(self.control_count, bool)
            or not isinstance(self.control_count, int)
            or self.control_count < 1
        ):
            raise ValueError("control_count must be a positive integer")


@dataclass(frozen=True, slots=True)
class NormalReturnModel:
    """Frozen same-clock median returns fitted before a chronological cutoff."""

    fit_before: datetime
    cells: tuple[NormalReturnCell, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.fit_before, datetime):
            raise ValueError("fit_before must be a datetime")
        if self.fit_before.tzinfo is None or self.fit_before.utcoffset() is None:
            raise ValueError("fit_before must be timezone-aware")
        if self.fit_before.utcoffset().total_seconds() != 0:
            raise ValueError("fit_before must be normalized to UTC")
        if not self.cells:
            raise ValueError("normal-return model must contain cells")
        keys = tuple((cell.instrument, cell.horizon_ms) for cell in self.cells)
        if len(keys) != len(set(keys)):
            raise ValueError("normal-return cells must be unique")

    def expected(self, instrument: str, horizon_ms: int) -> float:
        for cell in self.cells:
            if cell.instrument == instrument and cell.horizon_ms == horizon_ms:
                return cell.expected_log_return
        raise KeyError(f"no normal-return cell for {(instrument, horizon_ms)!r}")


@dataclass(frozen=True, slots=True)
class AbnormalReturn:
    event: EventReturn
    expected_log_return: float
    abnormal_log_return: float


@dataclass(frozen=True, slots=True)
class EventStudyEstimate:
    split: str
    instrument: str
    horizon_ms: int
    event_count: int
    mean_abnormal_return: float
    median_abnormal_return: float
    standard_error: float | None
    confidence_interval_95: tuple[float, float] | None
    sign_flip_pvalue: float | None


def fit_normal_return_model(
    controls: Iterable[ControlReturn],
    *,
    fit_before: datetime,
    minimum_controls: int = 3,
) -> NormalReturnModel:
    """Fit per-instrument/horizon medians using controls strictly before the cutoff."""

    if (
        isinstance(minimum_controls, bool)
        or not isinstance(minimum_controls, int)
        or minimum_controls < 1
    ):
        raise ValueError("minimum_controls must be positive")
    if not isinstance(fit_before, datetime):
        raise ValueError("fit_before must be a datetime")
    if fit_before.tzinfo is None or fit_before.utcoffset() is None:
        raise ValueError("fit_before must be timezone-aware")
    grouped: dict[tuple[str, int], list[float]] = defaultdict(list)
    for observation in controls:
        if observation.observed_at < fit_before:
            grouped[(observation.instrument, observation.horizon_ms)].append(
                observation.log_return
            )
    if not grouped:
        raise ValueError("no controls precede the normal-return fit cutoff")
    cells: list[NormalReturnCell] = []
    for (instrument, horizon_ms), values in sorted(grouped.items()):
        if len(values) < minimum_controls:
            raise ValueError(
                f"only {len(values)} controls for {(instrument, horizon_ms)!r}; "
                f"minimum is {minimum_controls}"
            )
        cells.append(
            NormalReturnCell(
                instrument=instrument,
                horizon_ms=horizon_ms,
                expected_log_return=median(values),
                control_count=len(values),
            )
        )
    return NormalReturnModel(fit_before=fit_before, cells=tuple(cells))


def calculate_abnormal_returns(
    events: Iterable[EventReturn], model: NormalReturnModel
) -> tuple[AbnormalReturn, ...]:
    """Subtract frozen expected returns without fitting on event outcomes."""

    results: list[AbnormalReturn] = []
    for event in events:
        try:
            expected = model.expected(event.instrument, event.horizon_ms)
        except KeyError as exc:
            raise ValueError(str(exc)) from exc
        results.append(
            AbnormalReturn(
                event=event,
                expected_log_return=expected,
                abnormal_log_return=event.log_return - expected,
            )
        )
    return tuple(results)


def _group_seed(seed: int, key: tuple[str, str, int], purpose: str) -> int:
    payload = f"{seed}|{purpose}|{key[0]}|{key[1]}|{key[2]}".encode()
    return int.from_bytes(hashlib.sha256(payload).digest()[:8], "big")


def _bootstrap_interval(values: list[float], repetitions: int, seed: int) -> tuple[float, float]:
    generator = random.Random(seed)
    estimates = sorted(
        mean(generator.choices(values, k=len(values))) for _ in range(repetitions)
    )
    lower_index = int(0.025 * (repetitions - 1))
    upper_index = int(0.975 * (repetitions - 1))
    return estimates[lower_index], estimates[upper_index]


def _sign_flip_pvalue(values: list[float], repetitions: int, seed: int) -> float:
    observed = abs(mean(values))
    tolerance = 1e-15
    if len(values) <= 16:
        estimates = (
            abs(mean([sign * value for sign, value in zip(signs, values, strict=True)]))
            for signs in itertools.product((-1, 1), repeat=len(values))
        )
        extreme = sum(estimate + tolerance >= observed for estimate in estimates)
        return extreme / (2 ** len(values))
    generator = random.Random(seed)
    extreme = 0
    for _ in range(repetitions):
        estimate = abs(mean([generator.choice((-1, 1)) * value for value in values]))
        extreme += estimate + tolerance >= observed
    return (extreme + 1) / (repetitions + 1)


def run_event_study(
    observations: Iterable[AbnormalReturn],
    split_policy: SplitPolicy,
    *,
    included_splits: tuple[SplitName, ...] = ("train", "validation"),
    allow_test: bool = False,
    bootstrap_repetitions: int = 2_000,
    random_seed: int = 0,
) -> tuple[EventStudyEstimate, ...]:
    """Estimate grouped abnormal returns with independent-event resampling."""

    if "test" in included_splits and not allow_test:
        raise FinalTestAccessError("test split requires explicit allow_test=True")
    if bootstrap_repetitions < 100:
        raise ValueError("bootstrap_repetitions must be at least 100")
    grouped: dict[tuple[str, str, int], list[float]] = defaultdict(list)
    seen: set[tuple[str, str, int]] = set()
    for observation in observations:
        split = split_policy.assign_timestamp(observation.event.released_at)
        if split not in included_splits:
            continue
        event_key = (
            observation.event.event_id,
            observation.event.instrument,
            observation.event.horizon_ms,
        )
        if event_key in seen:
            raise ValueError(f"duplicate abnormal-return event key {event_key!r}")
        seen.add(event_key)
        grouped[(split, observation.event.instrument, observation.event.horizon_ms)].append(
            observation.abnormal_log_return
        )

    estimates: list[EventStudyEstimate] = []
    for key, values in sorted(grouped.items()):
        interval = None
        standard_error = None
        pvalue = None
        if len(values) >= 2:
            standard_error = stdev(values) / sqrt(len(values))
            interval = _bootstrap_interval(
                values,
                bootstrap_repetitions,
                _group_seed(random_seed, key, "bootstrap"),
            )
            pvalue = _sign_flip_pvalue(
                values,
                bootstrap_repetitions,
                _group_seed(random_seed, key, "sign-flip"),
            )
        estimates.append(
            EventStudyEstimate(
                split=key[0],
                instrument=key[1],
                horizon_ms=key[2],
                event_count=len(values),
                mean_abnormal_return=mean(values),
                median_abnormal_return=median(values),
                standard_error=standard_error,
                confidence_interval_95=interval,
                sign_flip_pvalue=pvalue,
            )
        )
    if not estimates:
        raise ValueError("no observations belong to the requested splits")
    return tuple(estimates)


def normal_return_model_to_dict(model: NormalReturnModel) -> dict[str, Any]:
    return {
        "cells": [
            {
                "control_count": cell.control_count,
                "expected_log_return": cell.expected_log_return,
                "horizon_ms": cell.horizon_ms,
                "instrument": cell.instrument,
            }
            for cell in model.cells
        ],
        "fit_before": format_timestamp(model.fit_before),
        "schema_version": "1",
    }


def event_study_estimate_to_dict(estimate: EventStudyEstimate) -> dict[str, Any]:
    return {
        "confidence_interval_95": (
            list(estimate.confidence_interval_95)
            if estimate.confidence_interval_95 is not None
            else None
        ),
        "event_count": estimate.event_count,
        "horizon_ms": estimate.horizon_ms,
        "instrument": estimate.instrument,
        "mean_abnormal_return": estimate.mean_abnormal_return,
        "median_abnormal_return": estimate.median_abnormal_return,
        "sign_flip_pvalue": estimate.sign_flip_pvalue,
        "split": estimate.split,
        "standard_error": estimate.standard_error,
    }
