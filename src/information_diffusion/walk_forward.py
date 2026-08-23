"""Expanding-window validation refits with a frozen final-test boundary."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from typing import Any

from information_diffusion.event_study import (
    calculate_abnormal_returns,
    fit_normal_return_model,
    normal_return_model_to_dict,
)
from information_diffusion.execution import (
    outcome_to_dict,
    run_sensitivity_grid,
    simulate_backtest,
    summarize_backtest,
)
from information_diffusion.execution_data import (
    FrozenPrediction,
    load_execution_quotes,
    load_predictions,
    prediction_to_dict,
)
from information_diffusion.execution_pipeline import (
    SimulationConfig,
    predictions_to_csv,
    records_to_jsonl,
    simulation_config_to_dict,
)
from information_diffusion.lead_lag import (
    build_lead_lag_features,
    build_lead_lag_rows,
    fit_lead_lag_model,
    lead_lag_model_to_dict,
)
from information_diffusion.research_data import load_control_returns, load_event_returns
from information_diffusion.research_pipeline import load_frozen_bundle
from information_diffusion.splits import SplitPolicy
from information_diffusion.storage import (
    archive_raw,
    atomic_write_text,
    canonical_json,
    sha256_bytes,
    sha256_file,
)

WALK_FORWARD_PIPELINE_VERSION = "0.1.0"


def generate_walk_forward_validation_predictions(
    event_returns_path: Path,
    control_returns_path: Path,
    frozen_model_path: Path,
    *,
    assumed_feature_receive_latency_us: int,
) -> tuple[tuple[FrozenPrediction, ...], tuple[dict[str, Any], ...]]:
    """Refit on prior releases before each validation prediction."""

    if (
        isinstance(assumed_feature_receive_latency_us, bool)
        or not isinstance(assumed_feature_receive_latency_us, int)
        or assumed_feature_receive_latency_us < 0
    ):
        raise ValueError("assumed_feature_receive_latency_us must be non-negative")
    bundle = load_frozen_bundle(frozen_model_path)
    if sha256_file(event_returns_path) != bundle.development_event_returns_sha256:
        raise ValueError(
            "event-return input does not match the development data frozen in the model"
        )
    if sha256_file(control_returns_path) != bundle.control_returns_sha256:
        raise ValueError("control-return input does not match the data frozen in the model")

    events = load_event_returns(event_returns_path)
    controls = load_control_returns(control_returns_path)
    metadata: dict[str, Any] = {}
    for event in events:
        previous = metadata.setdefault(event.event_id, event.released_at)
        if previous != event.released_at:
            raise ValueError(f"inconsistent release time for {event.event_id}")
    validation_events = sorted(
        (
            (released_at, event_id)
            for event_id, released_at in metadata.items()
            if bundle.split_policy.assign_timestamp(released_at) == "validation"
        ),
        key=lambda item: (item[0], item[1]),
    )
    if not validation_events:
        raise ValueError("development input contains no validation events")

    predictions: list[FrozenPrediction] = []
    fold_records: list[dict[str, Any]] = []
    spec = bundle.lead_lag_model.spec
    maximum_horizon_ms = bundle.split_policy.maximum_horizon_ms
    for fold_number, (released_at, event_id) in enumerate(validation_events, start=1):
        validation_end = released_at + timedelta(
            milliseconds=maximum_horizon_ms,
            microseconds=1,
        )
        fold_policy = SplitPolicy(
            train_end=released_at,
            validation_end=validation_end,
            test_end=validation_end + timedelta(microseconds=1),
            maximum_horizon_ms=maximum_horizon_ms,
        )
        normal_model = fit_normal_return_model(
            controls,
            fit_before=released_at,
            minimum_controls=min(cell.control_count for cell in bundle.normal_return_model.cells),
        )
        training_events = tuple(event for event in events if event.released_at < released_at)
        training_abnormal = calculate_abnormal_returns(training_events, normal_model)
        training_rows = build_lead_lag_rows(training_abnormal, fold_policy, spec)
        model = fit_lead_lag_model(
            training_rows,
            spec,
            minimum_training_events=bundle.lead_lag_model.training_event_count,
        )

        current_early_events = tuple(
            event
            for event in events
            if event.event_id == event_id
            and event.horizon_ms == spec.early_horizon_ms
            and event.instrument in (spec.rate_instrument, spec.target_instrument)
        )
        current_abnormal = calculate_abnormal_returns(current_early_events, normal_model)
        current_features = build_lead_lag_features(current_abnormal, fold_policy, spec)
        if len(current_features) != 1 or current_features[0].event_id != event_id:
            raise ValueError(f"fold {fold_number} did not produce exactly one causal feature row")
        features = current_features[0]
        prediction = FrozenPrediction(
            event_id=event_id,
            released_at=released_at,
            split="validation",
            instrument=spec.target_instrument,
            signal_available_at=released_at
            + timedelta(
                milliseconds=spec.early_horizon_ms,
                microseconds=assumed_feature_receive_latency_us,
            ),
            predicted_late_log_return=model.predict(features),
        )
        predictions.append(prediction)
        fold_records.append(
            {
                "cutoff": {
                    "maximum_horizon_ms": maximum_horizon_ms,
                    "train_end": prediction_to_dict(prediction)["released_at"],
                },
                "fold_number": fold_number,
                "lead_lag_model": lead_lag_model_to_dict(model),
                "normal_return_model": normal_return_model_to_dict(normal_model),
                "prediction": prediction_to_dict(prediction),
                "training_event_ids": [
                    row.event_id for row in training_rows if row.split == "train"
                ],
            }
        )
    return tuple(predictions), tuple(fold_records)


def run_walk_forward_validation_simulation(
    event_returns_path: Path,
    control_returns_path: Path,
    frozen_model_path: Path,
    execution_quotes_path: Path,
    output_dir: Path,
    config: SimulationConfig,
) -> dict[str, Any]:
    """Write expanding-window validation predictions, fills, sensitivity, and provenance."""

    archive_root = output_dir / "raw" / "sha256"
    input_specs = {
        "control_returns": control_returns_path,
        "development_event_returns": event_returns_path,
        "execution_quotes": execution_quotes_path,
        "frozen_model": frozen_model_path,
    }
    archived: dict[str, dict[str, str]] = {}
    for name, path in sorted(input_specs.items()):
        digest, archive = archive_raw(path, archive_root)
        archived[name] = {
            "archive": archive.relative_to(output_dir).as_posix(),
            "sha256": digest,
        }

    bundle = load_frozen_bundle(frozen_model_path)
    if config.instrument.instrument != bundle.lead_lag_model.spec.target_instrument:
        raise ValueError("execution instrument does not match the frozen target instrument")
    predictions, folds = generate_walk_forward_validation_predictions(
        event_returns_path,
        control_returns_path,
        frozen_model_path,
        assumed_feature_receive_latency_us=config.assumed_feature_receive_latency_us,
    )
    prediction_payload = predictions_to_csv(predictions)
    prediction_path = output_dir / "walk_forward_predictions.csv"
    atomic_write_text(prediction_path, prediction_payload)
    fold_payload = records_to_jsonl(list(folds))
    atomic_write_text(output_dir / "walk_forward_models.jsonl", fold_payload)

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
    atomic_write_text(output_dir / "walk_forward_outcomes.jsonl", outcome_payload)

    report = {
        "configuration": simulation_config_to_dict(config),
        "exit_horizon_ms": exit_horizon_ms,
        "fold_count": len(folds),
        "metrics": summarize_backtest(outcomes),
        "refit_policy": "expanding_window_before_each_validation_release",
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
    atomic_write_text(output_dir / "walk_forward_report.json", report_payload)

    output_payloads = {
        "walk_forward_models.jsonl": fold_payload,
        "walk_forward_outcomes.jsonl": outcome_payload,
        "walk_forward_predictions.csv": prediction_payload,
        "walk_forward_report.json": report_payload,
    }
    manifest = {
        "configuration": simulation_config_to_dict(config),
        "counts": {
            "execution_quotes": len(execution_quotes),
            "folds": len(folds),
            "predictions": len(frozen_predictions),
        },
        "inputs": archived,
        "outputs": {
            name: {"sha256": sha256_bytes(payload.encode("utf-8"))}
            for name, payload in sorted(output_payloads.items())
        },
        "pipeline_version": WALK_FORWARD_PIPELINE_VERSION,
        "schema_version": "1",
        "test_split_accessed": False,
    }
    atomic_write_text(
        output_dir / "walk_forward_manifest.json", f"{canonical_json(manifest)}\n"
    )
    return manifest
