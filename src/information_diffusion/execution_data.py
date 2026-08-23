"""Strict prediction and event-scoped executable-quote interchange records."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import datetime
from math import isfinite
from pathlib import Path

from information_diffusion.domain import Quote, format_timestamp, parse_timestamp

PREDICTION_FIELDS = {
    "event_id",
    "released_at",
    "split",
    "instrument",
    "signal_available_at",
    "predicted_late_log_return",
}
EXECUTION_QUOTE_FIELDS = {
    "event_id",
    "instrument",
    "exchange_timestamp",
    "receive_timestamp",
    "sequence",
    "bid_ticks",
    "ask_ticks",
    "bid_size",
    "ask_size",
}


def _text(value: str, *, field: str) -> str:
    if not isinstance(value, str) or not value or value.strip() != value:
        raise ValueError(f"{field} must be non-empty without surrounding whitespace")
    return value


def _integer(value: str, *, field: str) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be an integer") from exc
    if str(parsed) != value:
        raise ValueError(f"{field} must use canonical integer formatting")
    return parsed


def _float(value: str, *, field: str) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a float") from exc
    if not isfinite(parsed):
        raise ValueError(f"{field} must be finite")
    return parsed


def _require_utc(value: datetime, *, field: str) -> None:
    if not isinstance(value, datetime):
        raise ValueError(f"{field} must be a datetime")
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    if value.utcoffset().total_seconds() != 0:
        raise ValueError(f"{field} must be normalized to UTC")


@dataclass(frozen=True, slots=True)
class FrozenPrediction:
    """One causal model output available before hypothetical order submission."""

    event_id: str
    released_at: datetime
    split: str
    instrument: str
    signal_available_at: datetime
    predicted_late_log_return: float

    def __post_init__(self) -> None:
        for field in ("event_id", "instrument"):
            _text(getattr(self, field), field=field)
        if self.split not in ("validation", "test"):
            raise ValueError("prediction split must be validation or test")
        _require_utc(self.released_at, field="released_at")
        _require_utc(self.signal_available_at, field="signal_available_at")
        if self.signal_available_at < self.released_at:
            raise ValueError("signal_available_at may not precede released_at")
        if not isfinite(self.predicted_late_log_return):
            raise ValueError("predicted_late_log_return must be finite")


@dataclass(frozen=True, slots=True)
class ExecutionQuote:
    """One event-scoped quote used for observation or hypothetical execution."""

    event_id: str
    quote: Quote

    def __post_init__(self) -> None:
        _text(self.event_id, field="event_id")
        if self.quote.receive_timestamp is None:
            raise ValueError("execution quotes require receive_timestamp")


def _validate_columns(path: Path, actual: set[str], expected: set[str], *, kind: str) -> None:
    if actual != expected:
        raise ValueError(
            f"{path}: invalid {kind} columns; "
            f"missing={sorted(expected - actual)}, unknown={sorted(actual - expected)}"
        )


def load_predictions(path: Path) -> tuple[FrozenPrediction, ...]:
    predictions: list[FrozenPrediction] = []
    seen: set[str] = set()
    with path.open("r", encoding="utf-8", newline="") as source:
        reader = csv.DictReader(source)
        _validate_columns(
            path,
            set(reader.fieldnames or []),
            PREDICTION_FIELDS,
            kind="prediction",
        )
        for line_number, record in enumerate(reader, start=2):
            try:
                prediction = FrozenPrediction(
                    event_id=_text(record["event_id"], field="event_id"),
                    released_at=parse_timestamp(record["released_at"], field="released_at"),
                    split=record["split"],
                    instrument=_text(record["instrument"], field="instrument"),
                    signal_available_at=parse_timestamp(
                        record["signal_available_at"], field="signal_available_at"
                    ),
                    predicted_late_log_return=_float(
                        record["predicted_late_log_return"],
                        field="predicted_late_log_return",
                    ),
                )
            except (TypeError, ValueError) as exc:
                raise ValueError(f"{path}:{line_number}: {exc}") from exc
            if prediction.event_id in seen:
                raise ValueError(f"{path}:{line_number}: duplicate prediction event_id")
            seen.add(prediction.event_id)
            predictions.append(prediction)
    if not predictions:
        raise ValueError(f"{path}: no predictions found")
    return tuple(sorted(predictions, key=lambda item: (item.released_at, item.event_id)))


def load_execution_quotes(path: Path) -> tuple[ExecutionQuote, ...]:
    records: list[ExecutionQuote] = []
    last_key: dict[tuple[str, str], tuple[datetime, int]] = {}
    sequences: dict[tuple[str, str], set[int]] = {}
    with path.open("r", encoding="utf-8", newline="") as source:
        reader = csv.DictReader(source)
        _validate_columns(
            path,
            set(reader.fieldnames or []),
            EXECUTION_QUOTE_FIELDS,
            kind="execution-quote",
        )
        for line_number, record in enumerate(reader, start=2):
            try:
                execution_quote = ExecutionQuote(
                    event_id=_text(record["event_id"], field="event_id"),
                    quote=Quote(
                        instrument=_text(record["instrument"], field="instrument"),
                        exchange_timestamp=parse_timestamp(
                            record["exchange_timestamp"], field="exchange_timestamp"
                        ),
                        receive_timestamp=parse_timestamp(
                            record["receive_timestamp"], field="receive_timestamp"
                        ),
                        sequence=_integer(record["sequence"], field="sequence"),
                        bid_ticks=_integer(record["bid_ticks"], field="bid_ticks"),
                        ask_ticks=_integer(record["ask_ticks"], field="ask_ticks"),
                        bid_size=_integer(record["bid_size"], field="bid_size"),
                        ask_size=_integer(record["ask_size"], field="ask_size"),
                    ),
                )
            except (TypeError, ValueError) as exc:
                raise ValueError(f"{path}:{line_number}: {exc}") from exc
            key = (execution_quote.event_id, execution_quote.quote.instrument)
            stream_key = (
                execution_quote.quote.exchange_timestamp,
                execution_quote.quote.sequence,
            )
            if key in last_key and stream_key <= last_key[key]:
                raise ValueError(f"{path}:{line_number}: non-increasing execution quote stream")
            stream_sequences = sequences.setdefault(key, set())
            if execution_quote.quote.sequence in stream_sequences:
                raise ValueError(f"{path}:{line_number}: duplicate execution quote sequence")
            stream_sequences.add(execution_quote.quote.sequence)
            last_key[key] = stream_key
            records.append(execution_quote)
    if not records:
        raise ValueError(f"{path}: no execution quotes found")
    return tuple(records)


def prediction_to_dict(prediction: FrozenPrediction) -> dict[str, str | float]:
    return {
        "event_id": prediction.event_id,
        "instrument": prediction.instrument,
        "predicted_late_log_return": prediction.predicted_late_log_return,
        "released_at": format_timestamp(prediction.released_at),
        "signal_available_at": format_timestamp(prediction.signal_available_at),
        "split": prediction.split,
    }

