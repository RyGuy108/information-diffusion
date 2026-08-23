from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from information_diffusion.domain import Event, Quote, parse_timestamp


def make_event() -> Event:
    return Event(
        event_id="cpi-1",
        event_type="CPI",
        scheduled_at=datetime(2025, 1, 15, 14, 30, tzinfo=UTC),
        released_at=datetime(2025, 1, 15, 14, 30, tzinfo=UTC),
        actual=Decimal("3.1"),
        consensus=Decimal("2.9"),
        unit="percent_yoy",
        source="fixture",
        source_revision="v1",
        retrieved_at=datetime(2025, 1, 16, tzinfo=UTC),
    )


def test_event_exposes_exact_decimal_surprise() -> None:
    assert make_event().surprise == Decimal("0.2")


def test_parse_timestamp_requires_offset_and_normalizes_to_utc() -> None:
    parsed = parse_timestamp("2025-01-15T08:30:00-06:00", field="released_at")

    assert parsed == datetime(2025, 1, 15, 14, 30, tzinfo=UTC)
    with pytest.raises(ValueError, match="UTC offset"):
        parse_timestamp("2025-01-15T08:30:00", field="released_at")


def test_quote_rejects_crossed_market() -> None:
    with pytest.raises(ValueError, match="may not exceed"):
        Quote(
            instrument="ES",
            exchange_timestamp=datetime(2025, 1, 15, 14, 30, tzinfo=UTC),
            sequence=1,
            bid_ticks=101,
            ask_ticks=100,
            bid_size=1,
            ask_size=1,
        )


def test_quote_rejects_non_integer_ticks() -> None:
    with pytest.raises(ValueError, match="bid_ticks must be a positive integer"):
        Quote(
            instrument="ES",
            exchange_timestamp=datetime(2025, 1, 15, 14, 30, tzinfo=UTC),
            sequence=1,
            bid_ticks=99.5,  # type: ignore[arg-type]
            ask_ticks=101,
            bid_size=1,
            ask_size=1,
        )


def test_quote_rejects_receive_time_before_exchange_time() -> None:
    exchange_time = datetime(2025, 1, 15, 14, 30, tzinfo=UTC)
    with pytest.raises(ValueError, match="may not precede"):
        Quote(
            instrument="ES",
            exchange_timestamp=exchange_time,
            sequence=1,
            bid_ticks=99,
            ask_ticks=101,
            bid_size=1,
            ask_size=1,
            receive_timestamp=exchange_time - timedelta(microseconds=1),
        )
