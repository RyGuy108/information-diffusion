"""Strict top-of-book quote CSV parsing."""

from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path

from information_diffusion.domain import Quote, parse_timestamp

QUOTE_FIELDS_V1 = {
    "instrument",
    "exchange_timestamp",
    "sequence",
    "bid_ticks",
    "ask_ticks",
    "bid_size",
    "ask_size",
}
QUOTE_FIELDS_V2 = QUOTE_FIELDS_V1 | {"receive_timestamp"}


def _integer(value: str, *, field: str) -> int:
    if not isinstance(value, str) or not value or value.strip() != value:
        raise ValueError(f"{field} must be an integer without surrounding whitespace")
    try:
        return int(value)
    except ValueError as exc:
        raise ValueError(f"{field} must be an integer") from exc


def load_quotes(path: Path) -> tuple[Quote, ...]:
    """Load strict quotes and validate stream order and unique sequence numbers."""

    quotes: list[Quote] = []
    last_key: dict[str, tuple[datetime, int]] = {}
    sequences: dict[str, set[int]] = {}
    with path.open("r", encoding="utf-8", newline="") as source:
        reader = csv.DictReader(source)
        actual_fields = set(reader.fieldnames or [])
        if actual_fields not in (QUOTE_FIELDS_V1, QUOTE_FIELDS_V2):
            missing = QUOTE_FIELDS_V1 - actual_fields
            unknown = actual_fields - QUOTE_FIELDS_V2
            raise ValueError(
                f"{path}: invalid quote columns; "
                f"missing={sorted(missing)}, unknown={sorted(unknown)}"
            )
        for line_number, record in enumerate(reader, start=2):
            try:
                quote = Quote(
                    instrument=record["instrument"],
                    exchange_timestamp=parse_timestamp(
                        record["exchange_timestamp"], field="exchange_timestamp"
                    ),
                    sequence=_integer(record["sequence"], field="sequence"),
                    bid_ticks=_integer(record["bid_ticks"], field="bid_ticks"),
                    ask_ticks=_integer(record["ask_ticks"], field="ask_ticks"),
                    bid_size=_integer(record["bid_size"], field="bid_size"),
                    ask_size=_integer(record["ask_size"], field="ask_size"),
                    receive_timestamp=(
                        parse_timestamp(record["receive_timestamp"], field="receive_timestamp")
                        if "receive_timestamp" in actual_fields
                        else None
                    ),
                )
            except (TypeError, ValueError) as exc:
                raise ValueError(f"{path}:{line_number}: {exc}") from exc
            key = (quote.exchange_timestamp, quote.sequence)
            if quote.instrument in last_key and key <= last_key[quote.instrument]:
                raise ValueError(
                    f"{path}:{line_number}: non-increasing quote stream for {quote.instrument}"
                )
            instrument_sequences = sequences.setdefault(quote.instrument, set())
            if quote.sequence in instrument_sequences:
                raise ValueError(
                    f"{path}:{line_number}: duplicate sequence {quote.sequence} "
                    f"for {quote.instrument}"
                )
            instrument_sequences.add(quote.sequence)
            last_key[quote.instrument] = key
            quotes.append(quote)
    if not quotes:
        raise ValueError(f"{path}: no quotes found")
    return tuple(quotes)
