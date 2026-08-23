"""Provider-neutral event and top-of-book quality audits."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import timedelta
from math import ceil
from typing import Any

from information_diffusion.alignment import (
    AlignmentConfig,
    AlignmentUnavailable,
    QuoteIndex,
    align_event,
)
from information_diffusion.domain import Event, Quote, format_timestamp


@dataclass(frozen=True, slots=True)
class AuditConfig:
    """Frozen requirements for one provider-neutral quality audit."""

    expected_instruments: tuple[str, ...]
    event_window_ms: int = 60_000
    freshness_ms: int = 1_000
    coevent_exclusion_ms: int = 60_000

    def __post_init__(self) -> None:
        if not self.expected_instruments:
            raise ValueError("expected_instruments must be non-empty")
        if len(self.expected_instruments) != len(set(self.expected_instruments)):
            raise ValueError("expected_instruments must be unique")
        for instrument in self.expected_instruments:
            if not isinstance(instrument, str) or not instrument.strip():
                raise ValueError("expected instruments must be non-empty strings")
        object.__setattr__(self, "expected_instruments", tuple(sorted(self.expected_instruments)))
        for field in ("event_window_ms", "freshness_ms", "coevent_exclusion_ms"):
            value = getattr(self, field)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{field} must be a non-negative integer")
        if self.event_window_ms == 0:
            raise ValueError("event_window_ms must be positive")


def _nearest_rank(values: list[int], quantile: float) -> int | None:
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, ceil(quantile * len(ordered)) - 1)
    return ordered[index]


def _instrument_audit(quotes: list[Quote]) -> dict[str, Any]:
    ordered = sorted(quotes, key=lambda quote: (quote.exchange_timestamp, quote.sequence))
    timestamp_ties = 0
    sequence_gap_count = 0
    missing_sequence_numbers = 0
    interquote_gaps_us: list[int] = []
    latency_us: list[int] = []
    for previous, current in zip(ordered, ordered[1:], strict=False):
        if current.exchange_timestamp == previous.exchange_timestamp:
            timestamp_ties += 1
        gap = current.sequence - previous.sequence
        if gap > 1:
            sequence_gap_count += 1
            missing_sequence_numbers += gap - 1
        interquote_gaps_us.append(
            (current.exchange_timestamp - previous.exchange_timestamp) // timedelta(microseconds=1)
        )
    for quote in ordered:
        if quote.receive_timestamp is not None:
            latency_us.append(
                (quote.receive_timestamp - quote.exchange_timestamp)
                // timedelta(microseconds=1)
            )
    return {
        "first_exchange_timestamp": format_timestamp(ordered[0].exchange_timestamp),
        "interquote_gap_us": {
            "max": max(interquote_gaps_us, default=None),
            "p50": _nearest_rank(interquote_gaps_us, 0.50),
            "p95": _nearest_rank(interquote_gaps_us, 0.95),
        },
        "last_exchange_timestamp": format_timestamp(ordered[-1].exchange_timestamp),
        "locked_quotes": sum(quote.bid_ticks == quote.ask_ticks for quote in ordered),
        "missing_sequence_numbers": missing_sequence_numbers,
        "quote_count": len(ordered),
        "receive_latency_us": {
            "count": len(latency_us),
            "max": max(latency_us, default=None),
            "p50": _nearest_rank(latency_us, 0.50),
            "p95": _nearest_rank(latency_us, 0.95),
        },
        "sequence_gap_count": sequence_gap_count,
        "timestamp_ties": timestamp_ties,
    }


def build_quality_audit(
    events: Iterable[Event],
    quotes: Iterable[Quote],
    config: AuditConfig,
) -> dict[str, Any]:
    """Return deterministic coverage, co-event, sequence, and latency diagnostics."""

    ordered_events = tuple(sorted(events, key=lambda event: (event.released_at, event.event_id)))
    ordered_quotes = tuple(quotes)
    if not ordered_events:
        raise ValueError("at least one event is required")
    if not ordered_quotes:
        raise ValueError("at least one quote is required")

    by_instrument: dict[str, list[Quote]] = defaultdict(list)
    for quote in ordered_quotes:
        by_instrument[quote.instrument].append(quote)
    instrument_reports = {
        instrument: _instrument_audit(by_instrument[instrument])
        for instrument in sorted(by_instrument)
    }

    coevents: list[dict[str, Any]] = []
    exclusion = timedelta(milliseconds=config.coevent_exclusion_ms)
    for index, event in enumerate(ordered_events):
        for other in ordered_events[index + 1 :]:
            distance = other.released_at - event.released_at
            if distance > exclusion:
                break
            coevents.append(
                {
                    "distance_ms": distance // timedelta(milliseconds=1),
                    "event_id": event.event_id,
                    "other_event_id": other.event_id,
                }
            )

    quote_index = QuoteIndex(ordered_quotes)
    alignment_config = AlignmentConfig(
        horizons_ms=(0, config.event_window_ms),
        freshness_ms=config.freshness_ms,
    )
    coverage_reasons: Counter[str] = Counter()
    complete_paths = 0
    for event in ordered_events:
        for instrument in config.expected_instruments:
            try:
                path = align_event(event, quote_index, instrument, alignment_config)
            except AlignmentUnavailable as exc:
                coverage_reasons[exc.reason] += 1
                continue
            if all(sample.quote is not None for sample in path.samples):
                complete_paths += 1
            else:
                coverage_reasons["missing_or_stale_sample"] += 1

    attempted_paths = len(ordered_events) * len(config.expected_instruments)
    return {
        "coevents": coevents,
        "configuration": {
            "coevent_exclusion_ms": config.coevent_exclusion_ms,
            "event_window_ms": config.event_window_ms,
            "expected_instruments": list(config.expected_instruments),
            "freshness_ms": config.freshness_ms,
        },
        "coverage": {
            "attempted_paths": attempted_paths,
            "complete_paths": complete_paths,
            "coverage_fraction": complete_paths / attempted_paths,
            "failures_by_reason": dict(sorted(coverage_reasons.items())),
        },
        "event_count": len(ordered_events),
        "instruments": instrument_reports,
        "quote_count": len(ordered_quotes),
        "receive_timestamp_fraction": (
            sum(quote.receive_timestamp is not None for quote in ordered_quotes)
            / len(ordered_quotes)
        ),
        "schema_version": "1",
    }
