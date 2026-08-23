"""Compare the C++20 replay output with the Python reference on exact samples."""

from __future__ import annotations

import argparse
import csv
import subprocess
import tempfile
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from information_diffusion.alignment import AlignmentConfig, QuoteIndex, align_event
from information_diffusion.domain import Event, Quote


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--binary", type=Path, required=True)
    arguments = parser.parse_args()
    start = datetime(2025, 1, 15, 14, 30, tzinfo=UTC)
    epoch = datetime(1970, 1, 1, tzinfo=UTC)

    def timestamp_ns(value: datetime) -> int:
        return (value - epoch) // timedelta(microseconds=1) * 1000

    quotes = tuple(
        Quote("ES", start + timedelta(milliseconds=offset), sequence, bid, ask, 10, 10)
        for offset, sequence, bid, ask in (
            (-1, 1, 99, 101),
            (0, 2, 100, 102),
            (100, 3, 104, 106),
            (250, 4, 108, 110),
            (500, 5, 109, 111),
            (1000, 6, 110, 112),
        )
    )
    events = tuple(
        Event(
            event_id=f"event-{index}",
            event_type="CPI",
            scheduled_at=start + timedelta(milliseconds=shift),
            released_at=start + timedelta(milliseconds=shift),
            actual=Decimal("3.1"),
            consensus=Decimal("3.0"),
            unit="percent_yoy",
            source="parity",
            source_revision="v1",
            retrieved_at=start + timedelta(days=1),
        )
        for index, shift in enumerate((0, 100))
    )
    horizons = (0, 100, 250, 500)
    config = AlignmentConfig(
        horizons_ms=horizons,
        freshness_ms=1000,
        half_life_sustain_samples=2,
        min_terminal_move_ticks_x2=1,
    )
    index = QuoteIndex(quotes)

    with tempfile.TemporaryDirectory(prefix="information-diffusion-parity-") as directory:
        root = Path(directory)
        quote_path = root / "quotes.csv"
        with quote_path.open("w", encoding="utf-8", newline="") as target:
            writer = csv.writer(target, lineterminator="\n")
            writer.writerow(
                (
                    "exchange_timestamp_ns",
                    "sequence",
                    "bid_ticks",
                    "ask_ticks",
                    "bid_size",
                    "ask_size",
                )
            )
            for quote in quotes:
                writer.writerow(
                    (
                        timestamp_ns(quote.exchange_timestamp),
                        quote.sequence,
                        quote.bid_ticks,
                        quote.ask_ticks,
                        quote.bid_size,
                        quote.ask_size,
                    )
                )
        event_path = root / "events.csv"
        with event_path.open("w", encoding="utf-8", newline="") as target:
            writer = csv.writer(target, lineterminator="\n")
            writer.writerow(("event_id", "released_at_ns"))
            for event in events:
                writer.writerow((event.event_id, timestamp_ns(event.released_at)))
        output_path = root / "aligned.csv"
        subprocess.run(
            (
                str(arguments.binary),
                "align",
                str(quote_path),
                str(event_path),
                ",".join(str(value) for value in horizons),
                "1000",
                "2",
                "1",
                str(output_path),
            ),
            check=True,
            timeout=10,
        )
        with output_path.open("r", encoding="utf-8", newline="") as source:
            actual_rows = list(csv.DictReader(source))

    expected_rows: list[dict[str, str]] = []
    for event in events:
        path = align_event(event, index, "ES", config)
        for sample in path.samples:
            expected_rows.append(
                {
                    "baseline_sequence": str(path.baseline.sequence),
                    "event_id": event.event_id,
                    "half_life_ms": "" if path.half_life_ms is None else str(path.half_life_ms),
                    "horizon_ms": str(sample.horizon_ms),
                    "mid_ticks_x2": "" if sample.quote is None else str(sample.quote.mid_ticks_x2),
                    "observed": "0" if sample.quote is None else "1",
                    "sequence": "" if sample.quote is None else str(sample.quote.sequence),
                }
            )
    if actual_rows != expected_rows:
        raise AssertionError(f"C++ replay diverged from Python reference: {actual_rows!r}")
    print(f"parity verified for {len(events)} events and {len(expected_rows)} samples")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
