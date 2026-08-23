from datetime import UTC, datetime, timedelta
from decimal import Decimal

from information_diffusion.audit import AuditConfig, build_quality_audit
from information_diffusion.domain import Event, Quote


def make_event(event_id: str, released_at: datetime) -> Event:
    return Event(
        event_id=event_id,
        event_type="CPI",
        scheduled_at=released_at,
        released_at=released_at,
        actual=Decimal("3.1"),
        consensus=Decimal("3.0"),
        unit="percent_yoy",
        source="fixture",
        source_revision="v1",
        retrieved_at=released_at + timedelta(days=1),
    )


def test_quality_audit_reports_sequence_latency_coevents_and_coverage() -> None:
    released_at = datetime(2025, 1, 15, 14, 30, tzinfo=UTC)
    events = [
        make_event("cpi-1", released_at),
        make_event("cpi-duplicate-clock", released_at + timedelta(milliseconds=500)),
    ]
    quotes = [
        Quote(
            "ES",
            released_at - timedelta(milliseconds=10),
            1,
            99,
            101,
            2,
            2,
            released_at - timedelta(milliseconds=9),
        ),
        Quote(
            "ES",
            released_at + timedelta(seconds=1),
            3,
            100,
            102,
            2,
            2,
            released_at + timedelta(seconds=1, microseconds=2_000),
        ),
    ]

    report = build_quality_audit(
        events,
        quotes,
        AuditConfig(
            expected_instruments=("ES",),
            event_window_ms=1000,
            freshness_ms=1000,
            coevent_exclusion_ms=1000,
        ),
    )

    assert report["coevents"][0]["distance_ms"] == 500
    assert report["instruments"]["ES"]["sequence_gap_count"] == 1
    assert report["instruments"]["ES"]["missing_sequence_numbers"] == 1
    assert report["instruments"]["ES"]["receive_latency_us"]["p50"] == 1000
    assert report["receive_timestamp_fraction"] == 1.0
    assert report["coverage"]["attempted_paths"] == 2

