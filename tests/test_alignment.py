from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from information_diffusion.alignment import (
    AlignmentConfig,
    AlignmentUnavailable,
    QuoteIndex,
    align_event,
)
from information_diffusion.domain import Quote
from information_diffusion.events import load_events
from information_diffusion.quotes import load_quotes

FIXTURES = Path(__file__).parent / "fixtures"


def fixture_config() -> AlignmentConfig:
    return AlignmentConfig(
        horizons_ms=(0, 100, 250, 500, 1000, 5000),
        freshness_ms=1000,
        half_life_sustain_samples=2,
    )


def test_alignment_uses_strict_pre_event_baseline_and_known_half_life() -> None:
    event = load_events(FIXTURES / "events.jsonl")[0]
    index = QuoteIndex(load_quotes(FIXTURES / "quotes.csv"))

    path = align_event(event, index, "ZT_SYNTH", fixture_config())

    assert path.baseline.sequence == 1
    assert path.samples[0].quote is not None
    assert path.samples[0].quote.sequence == 2
    assert path.samples[2].quote is not None
    assert path.samples[2].quote.exchange_timestamp <= path.samples[2].target_at
    assert path.half_life_ms == 250
    assert path.samples[-1].log_return == pytest.approx(-0.007528266420791604)


def test_slower_es_path_has_later_half_life() -> None:
    event = load_events(FIXTURES / "events.jsonl")[0]
    index = QuoteIndex(load_quotes(FIXTURES / "quotes.csv"))

    path = align_event(event, index, "ES_SYNTH", fixture_config())

    assert path.half_life_ms == 1000


def test_stale_sample_is_explicitly_missing() -> None:
    event = load_events(FIXTURES / "events.jsonl")[0]
    baseline_time = event.released_at - timedelta(milliseconds=1)
    quotes = QuoteIndex(
        [
            Quote("ES", baseline_time, 1, 99, 101, 1, 1),
            Quote("ES", event.released_at, 2, 100, 102, 1, 1),
        ]
    )
    config = AlignmentConfig(horizons_ms=(0, 100), freshness_ms=50)

    path = align_event(event, quotes, "ES", config)

    assert path.samples[0].quote is not None
    assert path.samples[1].quote is None
    assert path.samples[1].log_return is None
    assert path.half_life_ms is None


def test_stale_baseline_rejects_path() -> None:
    event = load_events(FIXTURES / "events.jsonl")[0]
    quotes = QuoteIndex(
        [
            Quote(
                "ES",
                datetime(2025, 1, 15, 14, 29, 50, tzinfo=UTC),
                1,
                99,
                101,
                1,
                1,
            )
        ]
    )

    with pytest.raises(AlignmentUnavailable) as error:
        align_event(event, quotes, "ES", fixture_config())
    assert error.value.reason == "stale_baseline"


def test_alignment_config_rejects_unsorted_horizons() -> None:
    with pytest.raises(ValueError, match="strictly increasing"):
        AlignmentConfig(horizons_ms=(100, 0), freshness_ms=100)


def test_quote_index_uses_last_sequence_at_same_timestamp() -> None:
    timestamp = datetime(2025, 1, 15, 14, 30, tzinfo=UTC)
    index = QuoteIndex(
        [
            Quote("ES", timestamp, 1, 99, 101, 1, 1),
            Quote("ES", timestamp, 2, 100, 102, 1, 1),
        ]
    )

    quote = index.at_or_before("ES", timestamp)

    assert quote is not None
    assert quote.sequence == 2
