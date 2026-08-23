from pathlib import Path

import pytest

from information_diffusion.events import load_events
from information_diffusion.quotes import load_quotes

FIXTURES = Path(__file__).parent / "fixtures"


def test_load_synthetic_inputs() -> None:
    events = load_events(FIXTURES / "events.jsonl")
    quotes = load_quotes(FIXTURES / "quotes.csv")

    assert len(events) == 1
    assert events[0].event_id == "cpi-synthetic-2025-01"
    assert len(quotes) == 21
    assert {quote.instrument for quote in quotes} == {"ES_SYNTH", "ZN_SYNTH", "ZT_SYNTH"}


def test_event_parser_rejects_unknown_fields(tmp_path: Path) -> None:
    path = tmp_path / "events.jsonl"
    path.write_text('{"schema_version":"1","unexpected":true}\n', encoding="utf-8")

    with pytest.raises(ValueError, match="invalid event fields"):
        load_events(path)


def test_quote_parser_rejects_non_increasing_stream(tmp_path: Path) -> None:
    path = tmp_path / "quotes.csv"
    path.write_text(
        "instrument,exchange_timestamp,sequence,bid_ticks,ask_ticks,bid_size,ask_size\n"
        "ES,2025-01-15T14:30:00.100Z,2,99,101,1,1\n"
        "ES,2025-01-15T14:30:00.050Z,3,99,101,1,1\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="non-increasing quote stream"):
        load_quotes(path)


def test_quote_parser_preserves_receive_timestamp(tmp_path: Path) -> None:
    path = tmp_path / "quotes.csv"
    path.write_text(
        "instrument,exchange_timestamp,receive_timestamp,sequence,bid_ticks,ask_ticks,"
        "bid_size,ask_size\n"
        "ES,2025-01-15T14:30:00Z,2025-01-15T14:30:00.001Z,1,99,101,1,1\n",
        encoding="utf-8",
    )

    quote = load_quotes(path)[0]

    assert quote.receive_timestamp is not None
    assert quote.receive_timestamp > quote.exchange_timestamp
