"""Prespecified cross-asset lead-lag regression and evaluation."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from math import isfinite, sqrt
from statistics import NormalDist, mean, stdev
from typing import Any, Literal

import numpy as np

from information_diffusion.event_study import AbnormalReturn, FinalTestAccessError
from information_diffusion.splits import SplitPolicy

ModelSplit = Literal["train", "validation", "test"]
FEATURE_NAMES = (
    "intercept",
    "early_rate_return",
    "early_target_return",
    "standardized_surprise",
)


@dataclass(frozen=True, slots=True)
class LeadLagSpec:
    """Frozen instruments and non-overlapping cumulative-return horizons."""

    rate_instrument: str
    target_instrument: str
    early_horizon_ms: int = 250
    late_horizon_ms: int = 5_000

    def __post_init__(self) -> None:
        if not self.rate_instrument or not self.target_instrument:
            raise ValueError("rate and target instruments must be non-empty")
        if self.rate_instrument == self.target_instrument:
            raise ValueError("rate and target instruments must differ")
        for field in ("early_horizon_ms", "late_horizon_ms"):
            value = getattr(self, field)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{field} must be a non-negative integer")
        if self.early_horizon_ms >= self.late_horizon_ms:
            raise ValueError("early_horizon_ms must be earlier than late_horizon_ms")


@dataclass(frozen=True, slots=True)
class LeadLagRow:
    """One independent release-level observation for the primary regression."""

    event_id: str
    released_at: datetime
    split: ModelSplit
    surprise: float
    early_rate_return: float
    early_target_return: float
    late_target_return: float

    def __post_init__(self) -> None:
        if not self.event_id:
            raise ValueError("event_id must be non-empty")
        if not isinstance(self.released_at, datetime):
            raise ValueError("released_at must be a datetime")
        if self.released_at.tzinfo is None or self.released_at.utcoffset() is None:
            raise ValueError("released_at must be timezone-aware")
        if self.released_at.utcoffset().total_seconds() != 0:
            raise ValueError("released_at must be normalized to UTC")
        if self.split not in ("train", "validation", "test"):
            raise ValueError("split must be train, validation, or test")
        for field in (
            "surprise",
            "early_rate_return",
            "early_target_return",
            "late_target_return",
        ):
            if not isfinite(getattr(self, field)):
                raise ValueError(f"{field} must be finite")


@dataclass(frozen=True, slots=True)
class LeadLagFeatures:
    """Causal early-window features that do not contain the late-return target."""

    event_id: str
    released_at: datetime
    split: ModelSplit
    surprise: float
    early_rate_return: float
    early_target_return: float

    def __post_init__(self) -> None:
        if not self.event_id:
            raise ValueError("event_id must be non-empty")
        if not isinstance(self.released_at, datetime):
            raise ValueError("released_at must be a datetime")
        if self.released_at.tzinfo is None or self.released_at.utcoffset() is None:
            raise ValueError("released_at must be timezone-aware")
        if self.released_at.utcoffset().total_seconds() != 0:
            raise ValueError("released_at must be normalized to UTC")
        if self.split not in ("train", "validation", "test"):
            raise ValueError("split must be train, validation, or test")
        for field in ("surprise", "early_rate_return", "early_target_return"):
            if not isfinite(getattr(self, field)):
                raise ValueError(f"{field} must be finite")


@dataclass(frozen=True, slots=True)
class LeadLagModel:
    """Frozen linear model with training-only preprocessing and robust inference."""

    spec: LeadLagSpec
    coefficients: tuple[float, ...]
    standard_errors_hc1: tuple[float, ...]
    pvalues_normal_hc1: tuple[float, ...]
    surprise_mean: float
    surprise_std: float
    training_event_count: int
    training_target_mean: float
    training_rmse: float
    design_condition_number: float

    def __post_init__(self) -> None:
        parameter_count = len(FEATURE_NAMES)
        for field in ("coefficients", "standard_errors_hc1", "pvalues_normal_hc1"):
            values = getattr(self, field)
            if len(values) != parameter_count or not all(isfinite(value) for value in values):
                raise ValueError(f"{field} must contain {parameter_count} finite values")
        if not all(0.0 <= pvalue <= 1.0 for pvalue in self.pvalues_normal_hc1):
            raise ValueError("pvalues_normal_hc1 must be between zero and one")
        if not isfinite(self.surprise_mean):
            raise ValueError("surprise_mean must be finite")
        if not isfinite(self.surprise_std) or self.surprise_std <= 0.0:
            raise ValueError("surprise_std must be finite and positive")
        if self.training_event_count <= parameter_count:
            raise ValueError("training_event_count must exceed the parameter count")
        if not isfinite(self.training_target_mean):
            raise ValueError("training_target_mean must be finite")
        if not isfinite(self.training_rmse) or self.training_rmse < 0.0:
            raise ValueError("training_rmse must be finite and non-negative")
        if not isfinite(self.design_condition_number) or self.design_condition_number <= 0.0:
            raise ValueError("design_condition_number must be finite and positive")

    def predict(self, row: LeadLagRow | LeadLagFeatures) -> float:
        standardized_surprise = (row.surprise - self.surprise_mean) / self.surprise_std
        features = (
            1.0,
            row.early_rate_return,
            row.early_target_return,
            standardized_surprise,
        )
        return sum(
            coefficient * value
            for coefficient, value in zip(self.coefficients, features, strict=True)
        )


def build_lead_lag_features(
    observations: Iterable[AbnormalReturn],
    split_policy: SplitPolicy,
    spec: LeadLagSpec,
) -> tuple[LeadLagFeatures, ...]:
    """Create early-only prediction features without reading the late target cell."""

    grouped: dict[str, dict[tuple[str, int], AbnormalReturn]] = defaultdict(dict)
    metadata: dict[str, tuple[datetime, float]] = {}
    units: set[str] = set()
    required = (
        (spec.rate_instrument, spec.early_horizon_ms),
        (spec.target_instrument, spec.early_horizon_ms),
    )
    for observation in observations:
        event = observation.event
        key = (event.instrument, event.horizon_ms)
        if key not in required:
            continue
        units.add(event.unit)
        if key in grouped[event.event_id]:
            raise ValueError(f"duplicate event feature for {(event.event_id, *key)!r}")
        grouped[event.event_id][key] = observation
        event_metadata = (event.released_at, float(event.surprise))
        previous = metadata.setdefault(event.event_id, event_metadata)
        if previous != event_metadata:
            raise ValueError(f"inconsistent event metadata for {event.event_id}")
    if len(units) != 1:
        raise ValueError(f"lead-lag feature surprises use inconsistent units: {sorted(units)}")

    features: list[LeadLagFeatures] = []
    for event_id, observations_by_key in grouped.items():
        missing = [key for key in required if key not in observations_by_key]
        if missing:
            raise ValueError(f"event {event_id} is missing required feature cells {missing!r}")
        released_at, surprise = metadata[event_id]
        assigned = split_policy.assign_timestamp(released_at)
        if assigned not in ("train", "validation", "test"):
            continue
        features.append(
            LeadLagFeatures(
                event_id=event_id,
                released_at=released_at,
                split=assigned,
                surprise=surprise,
                early_rate_return=observations_by_key[required[0]].abnormal_log_return,
                early_target_return=observations_by_key[required[1]].abnormal_log_return,
            )
        )
    if not features:
        raise ValueError("no complete lead-lag feature rows were produced")
    return tuple(sorted(features, key=lambda row: (row.released_at, row.event_id)))


@dataclass(frozen=True, slots=True)
class EvaluationMetrics:
    split: str
    event_count: int
    rmse: float
    baseline_rmse: float
    out_of_sample_r2: float | None
    mean_error: float
    mean_absolute_error: float
    direction_accuracy: float


@dataclass(frozen=True, slots=True)
class MultipleTestResult:
    name: str
    raw_pvalue: float
    adjusted_pvalue: float
    reject: bool


def build_lead_lag_rows(
    observations: Iterable[AbnormalReturn],
    split_policy: SplitPolicy,
    spec: LeadLagSpec,
) -> tuple[LeadLagRow, ...]:
    """Create one row per event from cumulative abnormal-return observations."""

    grouped: dict[str, dict[tuple[str, int], AbnormalReturn]] = defaultdict(dict)
    metadata: dict[str, tuple[datetime, float]] = {}
    units: set[str] = set()
    for observation in observations:
        event = observation.event
        units.add(event.unit)
        key = (event.instrument, event.horizon_ms)
        if key in grouped[event.event_id]:
            raise ValueError(f"duplicate event return for {(event.event_id, *key)!r}")
        grouped[event.event_id][key] = observation
        event_metadata = (event.released_at, float(event.surprise))
        previous = metadata.setdefault(event.event_id, event_metadata)
        if previous != event_metadata:
            raise ValueError(f"inconsistent event metadata for {event.event_id}")
    if len(units) != 1:
        raise ValueError(f"lead-lag surprises use inconsistent units: {sorted(units)}")

    required = (
        (spec.rate_instrument, spec.early_horizon_ms),
        (spec.target_instrument, spec.early_horizon_ms),
        (spec.target_instrument, spec.late_horizon_ms),
    )
    rows: list[LeadLagRow] = []
    for event_id, observations_by_key in grouped.items():
        missing = [key for key in required if key not in observations_by_key]
        if missing:
            raise ValueError(f"event {event_id} is missing required lead-lag cells {missing!r}")
        released_at, surprise = metadata[event_id]
        if not isfinite(surprise):
            raise ValueError(f"event {event_id} surprise is not finite as float")
        assigned = split_policy.assign_timestamp(released_at)
        if assigned not in ("train", "validation", "test"):
            continue
        early_rate = observations_by_key[required[0]].abnormal_log_return
        early_target = observations_by_key[required[1]].abnormal_log_return
        cumulative_target = observations_by_key[required[2]].abnormal_log_return
        rows.append(
            LeadLagRow(
                event_id=event_id,
                released_at=released_at,
                split=assigned,
                surprise=surprise,
                early_rate_return=early_rate,
                early_target_return=early_target,
                late_target_return=cumulative_target - early_target,
            )
        )
    if not rows:
        raise ValueError("no complete lead-lag event rows were produced")
    return tuple(sorted(rows, key=lambda row: (row.released_at, row.event_id)))


def _design_matrix(
    rows: list[LeadLagRow], surprise_mean: float, surprise_std: float
) -> np.ndarray:
    return np.asarray(
        [
            (
                1.0,
                row.early_rate_return,
                row.early_target_return,
                (row.surprise - surprise_mean) / surprise_std,
            )
            for row in rows
        ],
        dtype=np.float64,
    )


def fit_lead_lag_model(
    rows: Iterable[LeadLagRow],
    spec: LeadLagSpec,
    *,
    minimum_training_events: int = 8,
    maximum_condition_number: float = 1e10,
) -> LeadLagModel:
    """Fit the primary OLS model on training events and calculate HC1 errors."""

    training = [row for row in rows if row.split == "train"]
    parameter_count = len(FEATURE_NAMES)
    required_events = max(minimum_training_events, parameter_count + 2)
    if len(training) < required_events:
        raise ValueError(
            f"lead-lag fit requires at least {required_events} training events; "
            f"found {len(training)}"
        )
    surprises = [row.surprise for row in training]
    surprise_mean = mean(surprises)
    surprise_std = stdev(surprises)
    if surprise_std == 0.0:
        raise ValueError("training surprises have zero variance")

    design = _design_matrix(training, surprise_mean, surprise_std)
    target = np.asarray([row.late_target_return for row in training], dtype=np.float64)
    rank = int(np.linalg.matrix_rank(design))
    if rank < parameter_count:
        raise ValueError(
            f"lead-lag design is rank deficient: rank={rank}, columns={parameter_count}"
        )
    condition_number = float(np.linalg.cond(design))
    if not isfinite(condition_number) or condition_number > maximum_condition_number:
        raise ValueError(
            f"lead-lag design condition number {condition_number:.6g} exceeds "
            f"limit {maximum_condition_number:.6g}"
        )

    coefficients, _, _, _ = np.linalg.lstsq(design, target, rcond=None)
    residuals = target - design @ coefficients
    bread = np.linalg.inv(design.T @ design)
    weighted_design = design * residuals[:, np.newaxis]
    meat = weighted_design.T @ weighted_design
    hc1_scale = len(training) / (len(training) - parameter_count)
    covariance = hc1_scale * bread @ meat @ bread
    variances = np.maximum(np.diag(covariance), 0.0)
    standard_errors = np.sqrt(variances)
    normal = NormalDist()
    pvalues = []
    for coefficient, standard_error in zip(coefficients, standard_errors, strict=True):
        if standard_error == 0.0:
            pvalues.append(0.0 if coefficient != 0.0 else 1.0)
        else:
            statistic = abs(float(coefficient / standard_error))
            pvalues.append(2.0 * (1.0 - normal.cdf(statistic)))

    training_rmse = sqrt(float(np.mean(residuals**2)))
    return LeadLagModel(
        spec=spec,
        coefficients=tuple(float(value) for value in coefficients),
        standard_errors_hc1=tuple(float(value) for value in standard_errors),
        pvalues_normal_hc1=tuple(pvalues),
        surprise_mean=surprise_mean,
        surprise_std=surprise_std,
        training_event_count=len(training),
        training_target_mean=float(np.mean(target)),
        training_rmse=training_rmse,
        design_condition_number=condition_number,
    )


def evaluate_lead_lag_model(
    model: LeadLagModel,
    rows: Iterable[LeadLagRow],
    *,
    split: ModelSplit = "validation",
    allow_test: bool = False,
) -> EvaluationMetrics:
    """Evaluate unseen events against a frozen training-mean baseline."""

    if split == "test" and not allow_test:
        raise FinalTestAccessError("test split requires explicit allow_test=True")
    selected = [row for row in rows if row.split == split]
    if not selected:
        raise ValueError(f"no rows belong to the {split} split")
    actual = np.asarray([row.late_target_return for row in selected], dtype=np.float64)
    predicted = np.asarray([model.predict(row) for row in selected], dtype=np.float64)
    errors = predicted - actual
    baseline_errors = model.training_target_mean - actual
    squared_error = float(np.sum(errors**2))
    baseline_squared_error = float(np.sum(baseline_errors**2))
    out_of_sample_r2 = (
        1.0 - squared_error / baseline_squared_error
        if baseline_squared_error > 0.0
        else None
    )
    direction_hits = sum(
        (prediction > 0.0) == (realized > 0.0)
        for prediction, realized in zip(predicted, actual, strict=True)
    )
    return EvaluationMetrics(
        split=split,
        event_count=len(selected),
        rmse=sqrt(float(np.mean(errors**2))),
        baseline_rmse=sqrt(float(np.mean(baseline_errors**2))),
        out_of_sample_r2=out_of_sample_r2,
        mean_error=float(np.mean(errors)),
        mean_absolute_error=float(np.mean(np.abs(errors))),
        direction_accuracy=direction_hits / len(selected),
    )


def benjamini_hochberg(
    pvalues: Mapping[str, float], *, alpha: float = 0.05
) -> tuple[MultipleTestResult, ...]:
    """Apply Benjamini-Hochberg false-discovery-rate adjustment."""

    if not 0.0 < alpha < 1.0:
        raise ValueError("alpha must be strictly between zero and one")
    if not pvalues:
        raise ValueError("at least one p-value is required")
    for name, pvalue in pvalues.items():
        if not name or not isfinite(pvalue) or not 0.0 <= pvalue <= 1.0:
            raise ValueError(f"invalid p-value for {name!r}")
    ordered = sorted(pvalues.items(), key=lambda item: (item[1], item[0]))
    adjusted: dict[str, float] = {}
    running_minimum = 1.0
    test_count = len(ordered)
    for rank, (name, pvalue) in reversed(list(enumerate(ordered, start=1))):
        running_minimum = min(running_minimum, pvalue * test_count / rank)
        adjusted[name] = min(running_minimum, 1.0)
    return tuple(
        MultipleTestResult(
            name=name,
            raw_pvalue=pvalues[name],
            adjusted_pvalue=adjusted[name],
            reject=adjusted[name] <= alpha,
        )
        for name in sorted(pvalues)
    )


def lead_lag_model_to_dict(model: LeadLagModel) -> dict[str, Any]:
    return {
        "coefficients": dict(zip(FEATURE_NAMES, model.coefficients, strict=True)),
        "design_condition_number": model.design_condition_number,
        "pvalues_normal_hc1": dict(
            zip(FEATURE_NAMES, model.pvalues_normal_hc1, strict=True)
        ),
        "schema_version": "1",
        "spec": {
            "early_horizon_ms": model.spec.early_horizon_ms,
            "late_horizon_ms": model.spec.late_horizon_ms,
            "rate_instrument": model.spec.rate_instrument,
            "target_instrument": model.spec.target_instrument,
        },
        "standard_errors_hc1": dict(
            zip(FEATURE_NAMES, model.standard_errors_hc1, strict=True)
        ),
        "surprise_mean": model.surprise_mean,
        "surprise_std": model.surprise_std,
        "training_event_count": model.training_event_count,
        "training_rmse": model.training_rmse,
        "training_target_mean": model.training_target_mean,
    }


def evaluation_metrics_to_dict(metrics: EvaluationMetrics) -> dict[str, Any]:
    return {
        "baseline_rmse": metrics.baseline_rmse,
        "direction_accuracy": metrics.direction_accuracy,
        "event_count": metrics.event_count,
        "mean_absolute_error": metrics.mean_absolute_error,
        "mean_error": metrics.mean_error,
        "out_of_sample_r2": metrics.out_of_sample_r2,
        "rmse": metrics.rmse,
        "split": metrics.split,
    }
