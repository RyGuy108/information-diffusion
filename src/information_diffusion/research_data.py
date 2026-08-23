"""Strict research-panel records for event and non-event control returns."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from math import isfinite
from pathlib import Path

from information_diffusion.domain import parse_timestamp

EVENT_RETURN_FIELDS = {
    "event_id",
    "released_at",
    "actual",
    "consensus",
    "unit",
    "instrument",
    "horizon_ms",
    "log_return",
}
CONTROL_RETURN_FIELDS = {
    "control_id",
    "observed_at",
    "instrument",
    "horizon_ms",
    "log_return",
}


def _text(value: str, *, field: str) -> str:
    if not isinstance(value, str) or not value or value.strip() != value:
        raise ValueError(f"{field} must be non-empty without surrounding whitespace")
    return value


def _integer(value: str, *, field: str) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be an integer") from exc
    if str(parsed) != value or parsed < 0:
        raise ValueError(f"{field} must be a canonical non-negative integer")
    return parsed


def _float(value: str, *, field: str) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a float") from exc
    if not isfinite(parsed):
        raise ValueError(f"{field} must be finite")
    return parsed


def _decimal(value: str, *, field: str) -> Decimal:
    try:
        parsed = Decimal(value)
    except (TypeError, InvalidOperation) as exc:
        raise ValueError(f"{field} must be a decimal") from exc
    if not parsed.is_finite():
        raise ValueError(f"{field} must be finite")
    return parsed


def _require_utc(value: datetime, *, field: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    if value.utcoffset().total_seconds() != 0:
        raise ValueError(f"{field} must be normalized to UTC")


@dataclass(frozen=True, slots=True)
class EventReturn:
    """One cumulative event return at one instrument/horizon."""

    event_id: str
    released_at: datetime
    actual: Decimal
    consensus: Decimal
    unit: str
    instrument: str
    horizon_ms: int
    log_return: float

    def __post_init__(self) -> None:
        for field in ("event_id", "unit", "instrument"):
            _text(getattr(self, field), field=field)
        _require_utc(self.released_at, field="released_at")
        if not isinstance(self.actual, Decimal) or not self.actual.is_finite():
            raise ValueError("actual must be a finite Decimal")
        if not isinstance(self.consensus, Decimal) or not self.consensus.is_finite():
            raise ValueError("consensus must be a finite Decimal")
        if (
            isinstance(self.horizon_ms, bool)
            or not isinstance(self.horizon_ms, int)
            or self.horizon_ms < 0
        ):
            raise ValueError("horizon_ms must be a non-negative integer")
        if not isfinite(self.log_return):
            raise ValueError("log_return must be finite")

    @property
    def surprise(self) -> Decimal:
        return self.actual - self.consensus


@dataclass(frozen=True, slots=True)
class ControlReturn:
    """One same-clock non-event control return."""

    control_id: str
    observed_at: datetime
    instrument: str
    horizon_ms: int
    log_return: float

    def __post_init__(self) -> None:
        for field in ("control_id", "instrument"):
            _text(getattr(self, field), field=field)
        _require_utc(self.observed_at, field="observed_at")
        if (
            isinstance(self.horizon_ms, bool)
            or not isinstance(self.horizon_ms, int)
            or self.horizon_ms < 0
        ):
            raise ValueError("horizon_ms must be a non-negative integer")
        if not isfinite(self.log_return):
            raise ValueError("log_return must be finite")


def _validate_columns(path: Path, actual: set[str], expected: set[str], *, kind: str) -> None:
    if actual != expected:
        raise ValueError(
            f"{path}: invalid {kind} columns; "
            f"missing={sorted(expected - actual)}, unknown={sorted(actual - expected)}"
        )


def load_event_returns(path: Path) -> tuple[EventReturn, ...]:
    """Load a strict event-return panel and enforce one row per event/instrument/horizon."""

    observations: list[EventReturn] = []
    seen: set[tuple[str, str, int]] = set()
    event_metadata: dict[str, tuple[datetime, Decimal, Decimal, str]] = {}
    with path.open("r", encoding="utf-8", newline="") as source:
        reader = csv.DictReader(source)
        _validate_columns(
            path,
            set(reader.fieldnames or []),
            EVENT_RETURN_FIELDS,
            kind="event-return",
        )
        for line_number, record in enumerate(reader, start=2):
            try:
                observation = EventReturn(
                    event_id=_text(record["event_id"], field="event_id"),
                    released_at=parse_timestamp(record["released_at"], field="released_at"),
                    actual=_decimal(record["actual"], field="actual"),
                    consensus=_decimal(record["consensus"], field="consensus"),
                    unit=_text(record["unit"], field="unit"),
                    instrument=_text(record["instrument"], field="instrument"),
                    horizon_ms=_integer(record["horizon_ms"], field="horizon_ms"),
                    log_return=_float(record["log_return"], field="log_return"),
                )
            except (TypeError, ValueError) as exc:
                raise ValueError(f"{path}:{line_number}: {exc}") from exc
            key = (observation.event_id, observation.instrument, observation.horizon_ms)
            if key in seen:
                raise ValueError(f"{path}:{line_number}: duplicate event-return key {key!r}")
            seen.add(key)
            metadata = (
                observation.released_at,
                observation.actual,
                observation.consensus,
                observation.unit,
            )
            previous_metadata = event_metadata.setdefault(observation.event_id, metadata)
            if previous_metadata != metadata:
                raise ValueError(
                    f"{path}:{line_number}: inconsistent metadata for {observation.event_id}"
                )
            observations.append(observation)
    if not observations:
        raise ValueError(f"{path}: no event returns found")
    return tuple(
        sorted(
            observations,
            key=lambda item: (item.released_at, item.event_id, item.instrument, item.horizon_ms),
        )
    )


def load_control_returns(path: Path) -> tuple[ControlReturn, ...]:
    """Load strict, unique same-clock non-event control returns."""

    observations: list[ControlReturn] = []
    seen: set[tuple[str, str, int]] = set()
    with path.open("r", encoding="utf-8", newline="") as source:
        reader = csv.DictReader(source)
        _validate_columns(
            path,
            set(reader.fieldnames or []),
            CONTROL_RETURN_FIELDS,
            kind="control-return",
        )
        for line_number, record in enumerate(reader, start=2):
            try:
                observation = ControlReturn(
                    control_id=_text(record["control_id"], field="control_id"),
                    observed_at=parse_timestamp(record["observed_at"], field="observed_at"),
                    instrument=_text(record["instrument"], field="instrument"),
                    horizon_ms=_integer(record["horizon_ms"], field="horizon_ms"),
                    log_return=_float(record["log_return"], field="log_return"),
                )
            except (TypeError, ValueError) as exc:
                raise ValueError(f"{path}:{line_number}: {exc}") from exc
            key = (observation.control_id, observation.instrument, observation.horizon_ms)
            if key in seen:
                raise ValueError(f"{path}:{line_number}: duplicate control-return key {key!r}")
            seen.add(key)
            observations.append(observation)
    if not observations:
        raise ValueError(f"{path}: no control returns found")
    return tuple(
        sorted(
            observations,
            key=lambda item: (item.observed_at, item.control_id, item.instrument, item.horizon_ms),
        )
    )
