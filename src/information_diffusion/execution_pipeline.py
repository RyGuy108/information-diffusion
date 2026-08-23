"""Deterministic validation-only economic simulation orchestration."""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any

from information_diffusion.event_study import calculate_abnormal_returns
from information_diffusion.execution import (
    ExecutionConfig,
    InstrumentExecutionSpec,
    outcome_to_dict,
    run_sensitivity_grid,
    simulate_backtest,
    summarize_backtest,
)
from information_diffusion.execution_data import (
    PREDICTION_FIELDS,
    FrozenPrediction,
    load_execution_quotes,
    load_predictions,
    prediction_to_dict,
)
from information_diffusion.lead_lag import build_lead_lag_features
from information_diffusion.research_data import load_event_returns
from information_diffusion.research_pipeline import load_frozen_bundle
from information_diffusion.storage import (
    archive_raw,
    atomic_write_text,
    canonical_json,
    sha256_bytes,
    sha256_file,
)

EXECUTION_PIPELINE_VERSION = "0.1.0"


@dataclass(frozen=True, slots=True)
class SimulationConfig:
    instrument: InstrumentExecutionSpec
    execution: ExecutionConfig
    assumed_feature_receive_latency_us: int
    sensitivity_order_latencies_us: tuple[int, ...]
    sensitivity_slippage_ticks: tuple[float, ...]

    def __post_init__(self) -> None:
        if (
            isinstance(self.assumed_feature_receive_latency_us, bool)
            or not isinstance(self.assumed_feature_receive_latency_us, int)
            or self.assumed_feature_receive_latency_us < 0
        ):
            raise ValueError("assumed_feature_receive_latency_us must be non-negative")
        if not self.sensitivity_order_latencies_us:
            raise ValueError("sensitivity_order_latencies_us must be non-empty")
        if not self.sensitivity_slippage_ticks:
            raise ValueError("sensitivity_slippage_ticks must be non-empty")
        if any(value < 0 for value in self.sensitivity_order_latencies_us):
            raise ValueError("sensitivity order latencies must be non-negative")
        if any(value < 0.0 for value in self.sensitivity_slippage_ticks):
            raise ValueError("sensitivity slippage must be non-negative")


def generate_validation_predictions(
    event_returns_path: Path,
    frozen_model_path: Path,
    *,
    assumed_feature_receive_latency_us: int,
) -> tuple[FrozenPrediction, ...]:
    """Generate validation predictions with an explicit feature-availability assumption."""

    bundle = load_frozen_bundle(frozen_model_path)
    actual_digest = sha256_file(event_returns_path)
    if actual_digest != bundle.development_event_returns_sha256:
        raise ValueError(
            "event-return input does not match the development data frozen in the model"
        )
    events = load_event_returns(event_returns_path)
    abnormal = calculate_abnormal_returns(events, bundle.normal_return_model)
    rows = build_lead_lag_features(abnormal, bundle.split_policy, bundle.lead_lag_model.spec)
    predictions = tuple(
        FrozenPrediction(
            event_id=row.event_id,
            released_at=row.released_at,
            split="validation",
            instrument=bundle.lead_lag_model.spec.target_instrument,
            signal_available_at=row.released_at
            + timedelta(
                milliseconds=bundle.lead_lag_model.spec.early_horizon_ms,
                microseconds=assumed_feature_receive_latency_us,
            ),
            predicted_late_log_return=bundle.lead_lag_model.predict(row),
        )
        for row in rows
        if row.split == "validation"
    )
    if not predictions:
        raise ValueError("no validation predictions were produced")
    return predictions


def predictions_to_csv(predictions: tuple[FrozenPrediction, ...]) -> str:
    target = io.StringIO(newline="")
    fieldnames = tuple(sorted(PREDICTION_FIELDS))
    writer = csv.DictWriter(target, fieldnames=fieldnames, lineterminator="\n")
    writer.writeheader()
    writer.writerows(prediction_to_dict(prediction) for prediction in predictions)
    return target.getvalue()


def records_to_jsonl(records: list[dict[str, Any]]) -> str:
    return "".join(f"{canonical_json(record)}\n" for record in records)


def simulation_config_to_dict(config: SimulationConfig) -> dict[str, Any]:
    return {
        "assumed_feature_receive_latency_us": config.assumed_feature_receive_latency_us,
        "execution": {
            "computation_latency_us": config.execution.computation_latency_us,
            "depth_penalty_ticks": config.execution.depth_penalty_ticks,
            "edge_buffer_ticks": config.execution.edge_buffer_ticks,
            "max_contracts": config.execution.max_contracts,
            "max_displayed_participation": config.execution.max_displayed_participation,
            "max_gross_notional": config.execution.max_gross_notional,
            "maximum_cumulative_loss": config.execution.maximum_cumulative_loss,
            "observed_quote_max_age_us": config.execution.observed_quote_max_age_us,
            "order_latency_us": config.execution.order_latency_us,
            "slippage_ticks_per_side": config.execution.slippage_ticks_per_side,
        },
        "instrument": {
            "contract_multiplier": config.instrument.contract_multiplier,
            "fee_per_contract_per_side": config.instrument.fee_per_contract_per_side,
            "instrument": config.instrument.instrument,
            "tick_size": config.instrument.tick_size,
            "tick_value": config.instrument.tick_value,
        },
        "sensitivity_order_latencies_us": list(
            sorted(set(config.sensitivity_order_latencies_us))
        ),
        "sensitivity_slippage_ticks": list(
            sorted(set(config.sensitivity_slippage_ticks))
        ),
    }


def run_validation_simulation(
    event_returns_path: Path,
    frozen_model_path: Path,
    execution_quotes_path: Path,
    output_dir: Path,
    config: SimulationConfig,
) -> dict[str, Any]:
    """Write predictions, outcomes, sensitivities, and a deterministic validation report."""

    archive_root = output_dir / "raw" / "sha256"
    event_digest, event_archive = archive_raw(event_returns_path, archive_root)
    model_digest, model_archive = archive_raw(frozen_model_path, archive_root)
    quote_digest, quote_archive = archive_raw(execution_quotes_path, archive_root)
    bundle = load_frozen_bundle(frozen_model_path)
    if config.instrument.instrument != bundle.lead_lag_model.spec.target_instrument:
        raise ValueError("execution instrument does not match the frozen target instrument")

    predictions = generate_validation_predictions(
        event_returns_path,
        frozen_model_path,
        assumed_feature_receive_latency_us=config.assumed_feature_receive_latency_us,
    )
    prediction_payload = predictions_to_csv(predictions)
    prediction_path = output_dir / "validation_predictions.csv"
    atomic_write_text(prediction_path, prediction_payload)

    # The simulator consumes the serialized frozen prediction boundary, not training objects.
    frozen_predictions = load_predictions(prediction_path)
    execution_quotes = load_execution_quotes(execution_quotes_path)
    exit_horizon_ms = bundle.lead_lag_model.spec.late_horizon_ms
    outcomes = simulate_backtest(
        frozen_predictions,
        execution_quotes,
        config.instrument,
        config.execution,
        exit_horizon_ms=exit_horizon_ms,
    )
    outcome_payload = records_to_jsonl([outcome_to_dict(outcome) for outcome in outcomes])
    outcome_path = output_dir / "execution_outcomes.jsonl"
    atomic_write_text(outcome_path, outcome_payload)

    report = {
        "configuration": simulation_config_to_dict(config),
        "exit_horizon_ms": exit_horizon_ms,
        "metrics": summarize_backtest(outcomes),
        "model_sha256": model_digest,
        "schema_version": "1",
        "sensitivity": list(
            run_sensitivity_grid(
                frozen_predictions,
                execution_quotes,
                config.instrument,
                config.execution,
                exit_horizon_ms=exit_horizon_ms,
                order_latencies_us=config.sensitivity_order_latencies_us,
                slippage_ticks_per_side=config.sensitivity_slippage_ticks,
            )
        ),
        "split": "validation",
        "test_split_accessed": False,
    }
    report_payload = f"{canonical_json(report)}\n"
    report_path = output_dir / "execution_report.json"
    atomic_write_text(report_path, report_payload)

    manifest = {
        "configuration": simulation_config_to_dict(config),
        "counts": {
            "execution_quotes": len(execution_quotes),
            "predictions": len(frozen_predictions),
        },
        "inputs": {
            "development_event_returns": {
                "archive": event_archive.relative_to(output_dir).as_posix(),
                "sha256": event_digest,
            },
            "execution_quotes": {
                "archive": quote_archive.relative_to(output_dir).as_posix(),
                "sha256": quote_digest,
            },
            "frozen_model": {
                "archive": model_archive.relative_to(output_dir).as_posix(),
                "sha256": model_digest,
            },
        },
        "outputs": {
            "execution_outcomes.jsonl": {
                "sha256": sha256_bytes(outcome_payload.encode("utf-8"))
            },
            "execution_report.json": {
                "sha256": sha256_bytes(report_payload.encode("utf-8"))
            },
            "validation_predictions.csv": {
                "sha256": sha256_bytes(prediction_payload.encode("utf-8"))
            },
        },
        "pipeline_version": EXECUTION_PIPELINE_VERSION,
        "schema_version": "1",
        "test_split_accessed": False,
    }
    atomic_write_text(output_dir / "execution_manifest.json", f"{canonical_json(manifest)}\n")
    return manifest
