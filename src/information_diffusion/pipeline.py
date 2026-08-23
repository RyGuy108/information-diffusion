"""Deterministic orchestration for the synthetic event-alignment dataset."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

from information_diffusion.alignment import (
    AlignmentConfig,
    AlignmentUnavailable,
    QuoteIndex,
    align_event,
)
from information_diffusion.domain import AlignedPath, Event, Quote, QuoteSample, format_timestamp
from information_diffusion.events import load_events
from information_diffusion.quotes import load_quotes
from information_diffusion.storage import (
    archive_raw,
    atomic_write_text,
    canonical_json,
    sha256_bytes,
)

PIPELINE_VERSION = "0.2.0"
OUTPUT_SCHEMA_VERSION = "2"


@dataclass(frozen=True, slots=True)
class BuildConfig:
    """Canonical, frozen inputs to one dataset build."""

    instruments: tuple[str, ...]
    alignment: AlignmentConfig

    def __post_init__(self) -> None:
        if not self.instruments:
            raise ValueError("instruments must be non-empty")
        for instrument in self.instruments:
            if not isinstance(instrument, str) or not instrument.strip():
                raise ValueError("instruments must contain non-empty strings")
            if instrument != instrument.strip():
                raise ValueError("instrument names may not have surrounding whitespace")
        if len(self.instruments) != len(set(self.instruments)):
            raise ValueError("instruments must be unique")
        object.__setattr__(self, "instruments", tuple(sorted(self.instruments)))


def _decimal_text(value: Decimal) -> str:
    return format(value, "f")


def _event_to_dict(event: Event) -> dict[str, Any]:
    return {
        "actual": _decimal_text(event.actual),
        "consensus": _decimal_text(event.consensus),
        "event_id": event.event_id,
        "event_type": event.event_type,
        "released_at": format_timestamp(event.released_at),
        "scheduled_at": format_timestamp(event.scheduled_at),
        "source": event.source,
        "source_revision": event.source_revision,
        "surprise": _decimal_text(event.surprise),
        "unit": event.unit,
    }


def _quote_to_dict(quote: Quote) -> dict[str, Any]:
    return {
        "ask_size": quote.ask_size,
        "ask_ticks": quote.ask_ticks,
        "bid_size": quote.bid_size,
        "bid_ticks": quote.bid_ticks,
        "exchange_timestamp": format_timestamp(quote.exchange_timestamp),
        "mid_ticks_x2": quote.mid_ticks_x2,
        "receive_timestamp": (
            format_timestamp(quote.receive_timestamp)
            if quote.receive_timestamp is not None
            else None
        ),
        "sequence": quote.sequence,
    }


def _sample_to_dict(sample: QuoteSample) -> dict[str, Any]:
    result: dict[str, Any] = {
        "horizon_ms": sample.horizon_ms,
        "observed": sample.quote is not None,
        "target_at": format_timestamp(sample.target_at),
    }
    if sample.quote is None:
        result["log_return"] = None
        result["quote"] = None
    else:
        result["log_return"] = sample.log_return
        result["quote"] = _quote_to_dict(sample.quote)
    return result


def aligned_path_to_dict(path: AlignedPath) -> dict[str, Any]:
    """Return the stable schema-version-1 representation of an aligned path."""

    return {
        "baseline": _quote_to_dict(path.baseline),
        "event": _event_to_dict(path.event),
        "half_life_ms": path.half_life_ms,
        "instrument": path.instrument,
        "samples": [_sample_to_dict(sample) for sample in path.samples],
        "schema_version": OUTPUT_SCHEMA_VERSION,
    }


def _jsonl(records: list[dict[str, Any]]) -> str:
    return "".join(f"{canonical_json(record)}\n" for record in records)


def _config_to_dict(config: BuildConfig) -> dict[str, Any]:
    return {
        "freshness_ms": config.alignment.freshness_ms,
        "half_life_sustain_samples": config.alignment.half_life_sustain_samples,
        "horizons_ms": list(config.alignment.horizons_ms),
        "instruments": list(config.instruments),
        "min_terminal_move_ticks_x2": config.alignment.min_terminal_move_ticks_x2,
    }


def build_dataset(
    events_path: Path,
    quotes_path: Path,
    output_dir: Path,
    config: BuildConfig,
) -> dict[str, Any]:
    """Build aligned paths, rejection audit, raw archives, and a deterministic manifest."""

    archive_root = output_dir / "raw" / "sha256"
    events_digest, events_archive = archive_raw(events_path, archive_root)
    quotes_digest, quotes_archive = archive_raw(quotes_path, archive_root)

    events = tuple(
        sorted(load_events(events_path), key=lambda event: (event.released_at, event.event_id))
    )
    quotes = load_quotes(quotes_path)
    quote_index = QuoteIndex(quotes)

    paths: list[AlignedPath] = []
    rejections: list[dict[str, Any]] = []
    rejection_counts: Counter[str] = Counter()
    for event in events:
        for instrument in config.instruments:
            try:
                paths.append(align_event(event, quote_index, instrument, config.alignment))
            except AlignmentUnavailable as exc:
                rejection_counts[exc.reason] += 1
                rejections.append(
                    {
                        "event_id": event.event_id,
                        "instrument": instrument,
                        "message": str(exc),
                        "reason": exc.reason,
                    }
                )

    path_records = [aligned_path_to_dict(path) for path in paths]
    path_payload = _jsonl(path_records)
    rejection_payload = _jsonl(rejections)
    paths_path = output_dir / "aligned_paths.jsonl"
    rejections_path = output_dir / "rejections.jsonl"
    atomic_write_text(paths_path, path_payload)
    atomic_write_text(rejections_path, rejection_payload)

    missing_samples = sum(
        sample.quote is None for path in paths for sample in path.samples
    )
    manifest: dict[str, Any] = {
        "configuration": _config_to_dict(config),
        "counts": {
            "aligned_paths": len(paths),
            "attempted_paths": len(events) * len(config.instruments),
            "events": len(events),
            "missing_samples": missing_samples,
            "quotes": len(quotes),
            "rejected_paths": len(rejections),
            "rejections_by_reason": dict(sorted(rejection_counts.items())),
        },
        "inputs": {
            "events": {
                "archive": events_archive.relative_to(output_dir).as_posix(),
                "sha256": events_digest,
            },
            "quotes": {
                "archive": quotes_archive.relative_to(output_dir).as_posix(),
                "sha256": quotes_digest,
            },
        },
        "outputs": {
            "aligned_paths": {
                "path": paths_path.relative_to(output_dir).as_posix(),
                "sha256": sha256_bytes(path_payload.encode("utf-8")),
            },
            "rejections": {
                "path": rejections_path.relative_to(output_dir).as_posix(),
                "sha256": sha256_bytes(rejection_payload.encode("utf-8")),
            },
        },
        "pipeline_version": PIPELINE_VERSION,
        "schema_version": OUTPUT_SCHEMA_VERSION,
    }
    atomic_write_text(output_dir / "manifest.json", f"{canonical_json(manifest)}\n")
    return manifest
