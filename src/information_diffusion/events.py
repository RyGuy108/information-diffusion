"""Strict event JSONL parsing."""

from __future__ import annotations

import json
from decimal import Decimal, InvalidOperation
from pathlib import Path

from information_diffusion.domain import Event, parse_timestamp

EVENT_FIELDS = {
    "schema_version",
    "event_id",
    "event_type",
    "scheduled_at",
    "released_at",
    "actual",
    "consensus",
    "unit",
    "source",
    "source_revision",
    "retrieved_at",
}


def _decimal_string(value: object, *, field: str) -> Decimal:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty decimal string")
    try:
        parsed = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError(f"{field} must be a decimal string") from exc
    if not parsed.is_finite():
        raise ValueError(f"{field} must be finite")
    return parsed


def load_events(path: Path) -> tuple[Event, ...]:
    """Load strict schema-version-1 events and reject duplicate identifiers."""

    events: list[Event] = []
    seen: set[str] = set()
    with path.open("r", encoding="utf-8") as source:
        for line_number, raw_line in enumerate(source, start=1):
            if not raw_line.strip():
                raise ValueError(f"{path}:{line_number}: blank lines are not allowed")
            try:
                record = json.loads(raw_line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{line_number}: invalid JSON: {exc.msg}") from exc
            if not isinstance(record, dict):
                raise ValueError(f"{path}:{line_number}: event record must be an object")
            actual_fields = set(record)
            if actual_fields != EVENT_FIELDS:
                missing = EVENT_FIELDS - actual_fields
                unknown = actual_fields - EVENT_FIELDS
                raise ValueError(
                    f"{path}:{line_number}: invalid event fields; "
                    f"missing={sorted(missing)}, unknown={sorted(unknown)}"
                )
            if record["schema_version"] != "1":
                raise ValueError(f"{path}:{line_number}: schema_version must be 1")
            try:
                event = Event(
                    event_id=record["event_id"],
                    event_type=record["event_type"],
                    scheduled_at=parse_timestamp(record["scheduled_at"], field="scheduled_at"),
                    released_at=parse_timestamp(record["released_at"], field="released_at"),
                    actual=_decimal_string(record["actual"], field="actual"),
                    consensus=_decimal_string(record["consensus"], field="consensus"),
                    unit=record["unit"],
                    source=record["source"],
                    source_revision=record["source_revision"],
                    retrieved_at=parse_timestamp(record["retrieved_at"], field="retrieved_at"),
                )
            except (TypeError, ValueError) as exc:
                raise ValueError(f"{path}:{line_number}: {exc}") from exc
            if event.event_id in seen:
                raise ValueError(f"{path}:{line_number}: duplicate event_id {event.event_id!r}")
            seen.add(event.event_id)
            events.append(event)
    if not events:
        raise ValueError(f"{path}: no events found")
    return tuple(events)

