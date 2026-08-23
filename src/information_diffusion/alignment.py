"""Backward-looking event-time quote alignment and reference path metrics."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from math import log

from information_diffusion.domain import AlignedPath, Event, Quote, QuoteSample


class AlignmentUnavailable(ValueError):
    """An event/instrument path cannot satisfy a required alignment invariant."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class AlignmentConfig:
    """Frozen settings for one deterministic alignment build."""

    horizons_ms: tuple[int, ...]
    freshness_ms: int
    half_life_sustain_samples: int = 2
    min_terminal_move_ticks_x2: int = 2

    def __post_init__(self) -> None:
        if not self.horizons_ms:
            raise ValueError("horizons_ms must be non-empty")
        if any(isinstance(value, bool) or not isinstance(value, int) for value in self.horizons_ms):
            raise ValueError("horizons_ms must contain integers")
        if self.horizons_ms != tuple(sorted(set(self.horizons_ms))):
            raise ValueError("horizons_ms must be unique and strictly increasing")
        if self.horizons_ms[0] < 0:
            raise ValueError("horizons_ms must be non-negative")
        for field in (
            "freshness_ms",
            "half_life_sustain_samples",
            "min_terminal_move_ticks_x2",
        ):
            value = getattr(self, field)
            if isinstance(value, bool) or not isinstance(value, int):
                raise ValueError(f"{field} must be an integer")
        if self.freshness_ms < 0:
            raise ValueError("freshness_ms must be non-negative")
        if self.half_life_sustain_samples < 1:
            raise ValueError("half_life_sustain_samples must be positive")
        if self.min_terminal_move_ticks_x2 < 1:
            raise ValueError("min_terminal_move_ticks_x2 must be positive")


class QuoteIndex:
    """Immutable per-instrument quote arrays supporting as-of lookup."""

    def __init__(self, quotes: Iterable[Quote]) -> None:
        grouped: dict[str, list[Quote]] = defaultdict(list)
        for quote in quotes:
            grouped[quote.instrument].append(quote)
        self._quotes: dict[str, tuple[Quote, ...]] = {}
        self._keys: dict[str, tuple[tuple[datetime, int], ...]] = {}
        self._timestamps: dict[str, tuple[datetime, ...]] = {}
        for instrument, instrument_quotes in grouped.items():
            ordered = tuple(
                sorted(
                    instrument_quotes,
                    key=lambda quote: (quote.exchange_timestamp, quote.sequence),
                )
            )
            keys = tuple((quote.exchange_timestamp, quote.sequence) for quote in ordered)
            if len(keys) != len(set(keys)):
                raise ValueError(f"duplicate quote key for {instrument}")
            sequences = tuple(quote.sequence for quote in ordered)
            if len(sequences) != len(set(sequences)):
                raise ValueError(f"duplicate quote sequence for {instrument}")
            self._quotes[instrument] = ordered
            self._keys[instrument] = keys
            self._timestamps[instrument] = tuple(quote.exchange_timestamp for quote in ordered)

    @property
    def instruments(self) -> tuple[str, ...]:
        return tuple(sorted(self._quotes))

    def strictly_before(self, instrument: str, target: datetime) -> Quote | None:
        timestamps = self._timestamps.get(instrument, ())
        index = bisect_left(timestamps, target) - 1
        if index < 0:
            return None
        return self._quotes[instrument][index]

    def at_or_before(self, instrument: str, target: datetime) -> Quote | None:
        timestamps = self._timestamps.get(instrument, ())
        index = bisect_right(timestamps, target) - 1
        if index < 0:
            return None
        return self._quotes[instrument][index]


def _is_fresh(quote: Quote, target: datetime, freshness: timedelta) -> bool:
    age = target - quote.exchange_timestamp
    return timedelta(0) <= age <= freshness


def _half_life_ms(
    baseline: Quote,
    samples: tuple[QuoteSample, ...],
    *,
    sustain_samples: int,
    min_terminal_move_ticks_x2: int,
) -> int | None:
    terminal = samples[-1].quote
    if terminal is None:
        return None
    total_move = abs(terminal.mid_ticks_x2 - baseline.mid_ticks_x2)
    if total_move < min_terminal_move_ticks_x2:
        return None
    for start in range(len(samples)):
        window = samples[start : start + sustain_samples]
        if len(window) < sustain_samples:
            return None
        if all(
            sample.quote is not None
            and abs(terminal.mid_ticks_x2 - sample.quote.mid_ticks_x2) * 2 <= total_move
            for sample in window
        ):
            return samples[start].horizon_ms
    return None


def align_event(
    event: Event,
    quotes: QuoteIndex,
    instrument: str,
    config: AlignmentConfig,
) -> AlignedPath:
    """Align one event/instrument using only quotes known by each target timestamp."""

    freshness = timedelta(milliseconds=config.freshness_ms)
    baseline = quotes.strictly_before(instrument, event.released_at)
    if baseline is None:
        raise AlignmentUnavailable(
            "missing_baseline",
            f"no {instrument} quote strictly before {event.released_at.isoformat()}",
        )
    if not _is_fresh(baseline, event.released_at, freshness):
        raise AlignmentUnavailable(
            "stale_baseline", f"latest {instrument} baseline exceeds the freshness limit"
        )

    samples: list[QuoteSample] = []
    for horizon_ms in config.horizons_ms:
        target_at = event.released_at + timedelta(milliseconds=horizon_ms)
        quote = quotes.at_or_before(instrument, target_at)
        if (
            quote is None
            or quote.exchange_timestamp < baseline.exchange_timestamp
            or not _is_fresh(quote, target_at, freshness)
        ):
            samples.append(
                QuoteSample(
                    horizon_ms=horizon_ms,
                    target_at=target_at,
                    quote=None,
                    log_return=None,
                )
            )
            continue
        samples.append(
            QuoteSample(
                horizon_ms=horizon_ms,
                target_at=target_at,
                quote=quote,
                log_return=log(quote.mid_ticks_x2 / baseline.mid_ticks_x2),
            )
        )

    frozen_samples = tuple(samples)
    return AlignedPath(
        event=event,
        instrument=instrument,
        baseline=baseline,
        samples=frozen_samples,
        half_life_ms=_half_life_ms(
            baseline,
            frozen_samples,
            sustain_samples=config.half_life_sustain_samples,
            min_terminal_move_ticks_x2=config.min_terminal_move_ticks_x2,
        ),
    )
