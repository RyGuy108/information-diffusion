"""Immutable domain records and correctness-critical invariants."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from math import isfinite


def parse_timestamp(value: str, *, field: str) -> datetime:
    """Parse an ISO-8601 timestamp, require an offset, and normalize it to UTC."""

    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty timestamp string")
    normalized = value.strip()
    if normalized.endswith("Z"):
        normalized = f"{normalized[:-1]}+00:00"
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise ValueError(f"{field} must be an ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a UTC offset")
    return parsed.astimezone(UTC)


def format_timestamp(value: datetime) -> str:
    """Return a stable UTC timestamp representation."""

    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _require_text(value: str, *, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be non-empty")
    if value != value.strip():
        raise ValueError(f"{field} may not have surrounding whitespace")
    return value


def _require_utc(value: datetime, *, field: str) -> None:
    if not isinstance(value, datetime):
        raise ValueError(f"{field} must be a datetime")
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    if value.utcoffset().total_seconds() != 0:
        raise ValueError(f"{field} must be normalized to UTC")


def _require_integer(value: int, *, field: str, minimum: int) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        qualifier = "positive" if minimum == 1 else "non-negative"
        raise ValueError(f"{field} must be a {qualifier} integer")


@dataclass(frozen=True, slots=True)
class Event:
    """One immutable, point-in-time macroeconomic release record."""

    event_id: str
    event_type: str
    scheduled_at: datetime
    released_at: datetime
    actual: Decimal
    consensus: Decimal
    unit: str
    source: str
    source_revision: str
    retrieved_at: datetime

    def __post_init__(self) -> None:
        for field in ("event_id", "event_type", "unit", "source", "source_revision"):
            _require_text(getattr(self, field), field=field)
        if self.event_type != "CPI":
            raise ValueError("event_type must be CPI in schema version 1")
        for field in ("scheduled_at", "released_at", "retrieved_at"):
            _require_utc(getattr(self, field), field=field)
        if self.scheduled_at > self.released_at:
            raise ValueError("scheduled_at must be no later than released_at")
        if self.released_at > self.retrieved_at:
            raise ValueError("released_at must be no later than retrieved_at")
        if not isinstance(self.actual, Decimal):
            raise ValueError("actual must be a Decimal")
        if not isinstance(self.consensus, Decimal):
            raise ValueError("consensus must be a Decimal")
        if not self.actual.is_finite():
            raise ValueError("actual must be finite")
        if not self.consensus.is_finite():
            raise ValueError("consensus must be finite")

    @property
    def surprise(self) -> Decimal:
        """Return the unstandardized first-release surprise."""

        return self.actual - self.consensus


@dataclass(frozen=True, slots=True)
class Quote:
    """One valid top-of-book state expressed in integer contract ticks."""

    instrument: str
    exchange_timestamp: datetime
    sequence: int
    bid_ticks: int
    ask_ticks: int
    bid_size: int
    ask_size: int
    receive_timestamp: datetime | None = None

    def __post_init__(self) -> None:
        _require_text(self.instrument, field="instrument")
        _require_utc(self.exchange_timestamp, field="exchange_timestamp")
        _require_integer(self.sequence, field="sequence", minimum=0)
        _require_integer(self.bid_ticks, field="bid_ticks", minimum=1)
        _require_integer(self.ask_ticks, field="ask_ticks", minimum=1)
        _require_integer(self.bid_size, field="bid_size", minimum=1)
        _require_integer(self.ask_size, field="ask_size", minimum=1)
        if self.bid_ticks > self.ask_ticks:
            raise ValueError("bid_ticks may not exceed ask_ticks")
        if self.receive_timestamp is not None:
            _require_utc(self.receive_timestamp, field="receive_timestamp")
            if self.receive_timestamp < self.exchange_timestamp:
                raise ValueError("receive_timestamp may not precede exchange_timestamp")

    @property
    def mid_ticks_x2(self) -> int:
        """Return twice the midpoint so half-tick prices remain exact."""

        return self.bid_ticks + self.ask_ticks


@dataclass(frozen=True, slots=True)
class QuoteSample:
    """One backward-looking as-of sample on an event-time grid."""

    horizon_ms: int
    target_at: datetime
    quote: Quote | None
    log_return: float | None

    def __post_init__(self) -> None:
        _require_integer(self.horizon_ms, field="horizon_ms", minimum=0)
        _require_utc(self.target_at, field="target_at")
        if (self.quote is None) != (self.log_return is None):
            raise ValueError("quote and log_return must either both be present or both be absent")
        if self.quote is not None:
            if self.quote.exchange_timestamp > self.target_at:
                raise ValueError("sample quote may not be later than its target")
            if not isfinite(self.log_return):
                raise ValueError("log_return must be finite")


@dataclass(frozen=True, slots=True)
class AlignedPath:
    """A baseline and sampled midpoint path for one event/instrument pair."""

    event: Event
    instrument: str
    baseline: Quote
    samples: tuple[QuoteSample, ...]
    half_life_ms: int | None

    def __post_init__(self) -> None:
        _require_text(self.instrument, field="instrument")
        if self.baseline.instrument != self.instrument:
            raise ValueError("baseline instrument must match path instrument")
        if self.baseline.exchange_timestamp >= self.event.released_at:
            raise ValueError("baseline quote must be strictly before released_at")
        if not self.samples:
            raise ValueError("samples must be non-empty")
        horizons = tuple(sample.horizon_ms for sample in self.samples)
        if horizons != tuple(sorted(set(horizons))):
            raise ValueError("sample horizons must be unique and strictly increasing")
        for sample in self.samples:
            if sample.quote is not None and sample.quote.instrument != self.instrument:
                raise ValueError("sample quote instrument must match path instrument")
        if self.half_life_ms is not None and self.half_life_ms not in horizons:
            raise ValueError("half_life_ms must be one of the sampled horizons")
