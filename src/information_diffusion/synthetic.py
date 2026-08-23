"""Deterministic research fixtures with no empirical or trading interpretation."""

from __future__ import annotations

import csv
import io
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from math import expm1
from pathlib import Path

from information_diffusion.domain import format_timestamp
from information_diffusion.research_data import EventReturn, load_event_returns
from information_diffusion.storage import atomic_write_text


def _csv_text(fieldnames: tuple[str, ...], rows: list[dict[str, object]]) -> str:
    target = io.StringIO(newline="")
    writer = csv.DictWriter(target, fieldnames=fieldnames, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return target.getvalue()


def _event_rows(dates: tuple[datetime, ...], *, start_index: int) -> list[dict[str, object]]:
    expected = {("ZT_SYNTH", 250): 0.0, ("ES_SYNTH", 250): 0.00001, ("ES_SYNTH", 5000): 0.00003}
    rows: list[dict[str, object]] = []
    consensus = Decimal("3.0")
    for offset, released_at in enumerate(dates):
        index = start_index + offset
        surprise = Decimal(((index * 7) % 13) - 6) / Decimal(10)
        surprise_float = float(surprise)
        early_rate = 0.003 * surprise_float + 0.0007 * ((index % 4) - 1.5)
        early_target = -0.001 * surprise_float + 0.0005 * ((index % 5) - 2)
        noise = 0.00005 * (((index * 3) % 5) - 2)
        late_target = (
            0.45 * early_rate + 0.20 * early_target - 0.0004 * surprise_float + noise
        )
        abnormal = {
            ("ZT_SYNTH", 250): early_rate,
            ("ES_SYNTH", 250): early_target,
            ("ES_SYNTH", 5000): early_target + late_target,
        }
        for instrument, horizon_ms in sorted(abnormal):
            rows.append(
                {
                    "actual": format(consensus + surprise, "f"),
                    "consensus": format(consensus, "f"),
                    "event_id": f"cpi-synthetic-{index:02d}",
                    "horizon_ms": horizon_ms,
                    "instrument": instrument,
                    "log_return": format(
                        expected[(instrument, horizon_ms)]
                        + abnormal[(instrument, horizon_ms)],
                        ".12g",
                    ),
                    "released_at": format_timestamp(released_at),
                    "unit": "percent_yoy",
                }
            )
    return rows


def write_research_fixture(output_dir: Path) -> dict[str, Path]:
    """Write separate development, final-test, and historical-control inputs."""

    development_dates = tuple(
        datetime(year, month, 15, 14, 30, tzinfo=UTC)
        for year, months in ((2020, range(1, 13)), (2021, range(1, 7)))
        for month in months
    )
    test_dates = tuple(datetime(2021, month, 15, 14, 30, tzinfo=UTC) for month in range(7, 11))
    event_fields = (
        "event_id",
        "released_at",
        "actual",
        "consensus",
        "unit",
        "instrument",
        "horizon_ms",
        "log_return",
    )
    development_path = output_dir / "development_event_returns.csv"
    test_path = output_dir / "final_test_event_returns.csv"
    atomic_write_text(
        development_path,
        _csv_text(event_fields, _event_rows(development_dates, start_index=0)),
    )
    atomic_write_text(
        test_path,
        _csv_text(event_fields, _event_rows(test_dates, start_index=len(development_dates))),
    )

    control_rows: list[dict[str, object]] = []
    centers = {("ZT_SYNTH", 250): 0.0, ("ES_SYNTH", 250): 0.00001, ("ES_SYNTH", 5000): 0.00003}
    offsets = (-3, -2, -1, 0, 0, 1, 2, 3)
    for index, offset in enumerate(offsets, start=1):
        observed_at = datetime(2019, index, 10, 14, 30, tzinfo=UTC)
        for instrument, horizon_ms in sorted(centers):
            control_rows.append(
                {
                    "control_id": f"control-{index:02d}",
                    "horizon_ms": horizon_ms,
                    "instrument": instrument,
                    "log_return": format(
                        centers[(instrument, horizon_ms)] + offset * 0.000001,
                        ".12g",
                    ),
                    "observed_at": format_timestamp(observed_at),
                }
            )
    controls_path = output_dir / "control_returns.csv"
    atomic_write_text(
        controls_path,
        _csv_text(
            ("control_id", "observed_at", "instrument", "horizon_ms", "log_return"),
            control_rows,
        ),
    )
    return {
        "control_returns": controls_path,
        "development_event_returns": development_path,
        "final_test_event_returns": test_path,
    }


def write_execution_fixture(
    event_returns_path: Path,
    output_path: Path,
    *,
    target_instrument: str = "ES_SYNTH",
    early_horizon_ms: int = 250,
    late_horizon_ms: int = 5_000,
) -> Path:
    """Write event-scoped BBO paths consistent with the synthetic return panel."""

    events = load_event_returns(event_returns_path)
    grouped: dict[str, dict[int, EventReturn]] = {}
    for event in events:
        if event.instrument == target_instrument and event.horizon_ms in (
            early_horizon_ms,
            late_horizon_ms,
        ):
            grouped.setdefault(event.event_id, {})[event.horizon_ms] = event
    rows: list[dict[str, object]] = []
    for index, event_id in enumerate(sorted(grouped)):
        observations = grouped[event_id]
        if set(observations) != {early_horizon_ms, late_horizon_ms}:
            raise ValueError(f"synthetic event {event_id} lacks target return horizons")
        early = observations[early_horizon_ms]
        late = observations[late_horizon_ms]
        released_at = early.released_at
        late_interval_return = late.log_return - early.log_return
        entry_mid = 10_000 + 10 * index
        exit_mid = max(2, entry_mid + round(expm1(late_interval_return) * entry_mid))
        timestamps = (
            (1, early_horizon_ms, entry_mid - 1, entry_mid),
            (2, early_horizon_ms + 2, entry_mid, entry_mid + 1),
            (3, late_horizon_ms + 1, exit_mid, exit_mid + 1),
        )
        for sequence, horizon_ms, bid_ticks, ask_ticks in timestamps:
            exchange_timestamp = released_at + timedelta(milliseconds=horizon_ms)
            rows.append(
                {
                    "ask_size": 20,
                    "ask_ticks": ask_ticks,
                    "bid_size": 20,
                    "bid_ticks": bid_ticks,
                    "event_id": event_id,
                    "exchange_timestamp": format_timestamp(exchange_timestamp),
                    "instrument": target_instrument,
                    "receive_timestamp": format_timestamp(
                        exchange_timestamp + timedelta(microseconds=500)
                    ),
                    "sequence": sequence,
                }
            )
    if not rows:
        raise ValueError("no synthetic execution quote rows were produced")
    atomic_write_text(
        output_path,
        _csv_text(
            (
                "event_id",
                "instrument",
                "exchange_timestamp",
                "receive_timestamp",
                "sequence",
                "bid_ticks",
                "ask_ticks",
                "bid_size",
                "ask_size",
            ),
            rows,
        ),
    )
    return output_path
