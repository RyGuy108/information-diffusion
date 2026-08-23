"""Reproducible reference benchmark for the Python event-alignment hotspot."""

from __future__ import annotations

import argparse
import json
import platform
import sys
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from statistics import median
from time import perf_counter

from information_diffusion.alignment import AlignmentConfig, QuoteIndex, align_event
from information_diffusion.domain import Event, Quote


def generate_workload(
    *, quote_count: int, event_count: int, quote_interval_us: int
) -> tuple[tuple[Quote, ...], tuple[Event, ...]]:
    if quote_count < 100 or event_count < 1 or quote_interval_us < 1:
        raise ValueError(
            "benchmark requires at least 100 quotes, one event, and a positive interval"
        )
    start = datetime(2020, 1, 1, tzinfo=UTC)
    quotes = tuple(
        Quote(
            instrument="ES_BENCH",
            exchange_timestamp=start + timedelta(microseconds=index * quote_interval_us),
            sequence=index,
            bid_ticks=10_000 + (index % 31),
            ask_ticks=10_001 + (index % 31),
            bid_size=100,
            ask_size=100,
        )
        for index in range(quote_count)
    )
    total_duration_us = (quote_count - 1) * quote_interval_us
    earliest_us = min(1_000_000, total_duration_us // 10)
    latest_us = total_duration_us - min(6_000_000, total_duration_us // 10)
    if latest_us <= earliest_us:
        raise ValueError("quote duration is too short for benchmark event windows")
    step_us = (latest_us - earliest_us) / max(event_count - 1, 1)
    events = tuple(
        Event(
            event_id=f"event-{index:06d}",
            event_type="CPI",
            scheduled_at=start + timedelta(microseconds=round(earliest_us + index * step_us)),
            released_at=start + timedelta(microseconds=round(earliest_us + index * step_us)),
            actual=Decimal("3.1"),
            consensus=Decimal("3.0"),
            unit="percent_yoy",
            source="benchmark",
            source_revision="v1",
            retrieved_at=start + timedelta(days=1),
        )
        for index in range(event_count)
    )
    return quotes, events


def run_benchmark(
    *,
    quote_count: int,
    event_count: int,
    quote_interval_us: int,
    horizons_ms: tuple[int, ...],
    repetitions: int,
) -> dict[str, object]:
    quotes, events = generate_workload(
        quote_count=quote_count,
        event_count=event_count,
        quote_interval_us=quote_interval_us,
    )
    config = AlignmentConfig(
        horizons_ms=horizons_ms,
        freshness_ms=max(1000, quote_interval_us // 1000 + 1),
        min_terminal_move_ticks_x2=1,
    )
    index_times: list[float] = []
    alignment_times: list[float] = []
    checksum = 0
    for _ in range(repetitions):
        started = perf_counter()
        index = QuoteIndex(quotes)
        index_times.append(perf_counter() - started)

        started = perf_counter()
        for event in events:
            path = align_event(event, index, "ES_BENCH", config)
            checksum += sum(
                sample.quote.sequence for sample in path.samples if sample.quote is not None
            )
        alignment_times.append(perf_counter() - started)
    median_alignment_seconds = median(alignment_times)
    sample_count = event_count * len(horizons_ms)
    return {
        "checksum": checksum,
        "environment": {
            "machine": platform.machine(),
            "platform": platform.platform(),
            "python": sys.version.split()[0],
        },
        "measurements": {
            "alignment_median_ms": median_alignment_seconds * 1000.0,
            "index_build_median_ms": median(index_times) * 1000.0,
            "samples_per_second": sample_count / median_alignment_seconds,
        },
        "repetitions": repetitions,
        "workload": {
            "event_count": event_count,
            "horizons_ms": list(horizons_ms),
            "quote_count": quote_count,
            "quote_interval_us": quote_interval_us,
            "samples_per_repetition": sample_count,
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--quote-count", type=int, default=500_000)
    parser.add_argument("--event-count", type=int, default=2_000)
    parser.add_argument("--quote-interval-us", type=int, default=100)
    parser.add_argument(
        "--horizons-ms",
        nargs="+",
        type=int,
        default=(0, 100, 250, 500, 1000, 5000),
    )
    parser.add_argument("--repetitions", type=int, default=5)
    arguments = parser.parse_args()
    report = run_benchmark(
        quote_count=arguments.quote_count,
        event_count=arguments.event_count,
        quote_interval_us=arguments.quote_interval_us,
        horizons_ms=tuple(arguments.horizons_ms),
        repetitions=arguments.repetitions,
    )
    print(json.dumps(report, sort_keys=True, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
