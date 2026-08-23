"""Deterministic development and explicitly gated final-test research workflows."""

from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from pathlib import Path
from typing import Any

import numpy as np

from information_diffusion.domain import format_timestamp, parse_timestamp
from information_diffusion.event_study import (
    NormalReturnCell,
    NormalReturnModel,
    calculate_abnormal_returns,
    event_study_estimate_to_dict,
    fit_normal_return_model,
    normal_return_model_to_dict,
    run_event_study,
)
from information_diffusion.lead_lag import (
    FEATURE_NAMES,
    LeadLagModel,
    LeadLagSpec,
    benjamini_hochberg,
    build_lead_lag_rows,
    evaluate_lead_lag_model,
    evaluation_metrics_to_dict,
    fit_lead_lag_model,
    lead_lag_model_to_dict,
)
from information_diffusion.research_data import load_control_returns, load_event_returns
from information_diffusion.splits import SplitPolicy
from information_diffusion.storage import (
    archive_raw,
    atomic_write_text,
    canonical_json,
    sha256_bytes,
    sha256_file,
)

RESEARCH_PIPELINE_VERSION = "0.1.0"


@dataclass(frozen=True, slots=True)
class ResearchConfig:
    split_policy: SplitPolicy
    lead_lag_spec: LeadLagSpec
    minimum_controls: int = 5
    minimum_training_events: int = 8
    bootstrap_repetitions: int = 2_000
    random_seed: int = 0

    def __post_init__(self) -> None:
        if (
            isinstance(self.minimum_controls, bool)
            or not isinstance(self.minimum_controls, int)
            or self.minimum_controls < 1
        ):
            raise ValueError("minimum_controls must be positive")
        if (
            isinstance(self.minimum_training_events, bool)
            or not isinstance(self.minimum_training_events, int)
            or self.minimum_training_events < 1
        ):
            raise ValueError("minimum_training_events must be positive")
        if (
            isinstance(self.bootstrap_repetitions, bool)
            or not isinstance(self.bootstrap_repetitions, int)
            or self.bootstrap_repetitions < 100
        ):
            raise ValueError("bootstrap_repetitions must be at least 100")
        if isinstance(self.random_seed, bool) or not isinstance(self.random_seed, int):
            raise ValueError("random_seed must be an integer")
        if self.lead_lag_spec.late_horizon_ms > self.split_policy.maximum_horizon_ms:
            raise ValueError("lead-lag late horizon exceeds the split policy maximum horizon")


@dataclass(frozen=True, slots=True)
class FrozenResearchBundle:
    split_policy: SplitPolicy
    normal_return_model: NormalReturnModel
    lead_lag_model: LeadLagModel
    bootstrap_repetitions: int
    random_seed: int
    development_event_returns_sha256: str
    control_returns_sha256: str

    def __post_init__(self) -> None:
        if self.normal_return_model.fit_before != self.split_policy.train_end:
            raise ValueError("normal-return fit cutoff must equal the frozen training cutoff")
        if self.lead_lag_model.spec.late_horizon_ms > self.split_policy.maximum_horizon_ms:
            raise ValueError("lead-lag horizon exceeds the frozen split-policy horizon")
        if self.bootstrap_repetitions < 100:
            raise ValueError("bootstrap_repetitions must be at least 100")
        if isinstance(self.random_seed, bool) or not isinstance(self.random_seed, int):
            raise ValueError("random_seed must be an integer")
        for field in (
            "development_event_returns_sha256",
            "control_returns_sha256",
        ):
            digest = getattr(self, field)
            if not isinstance(digest, str) or len(digest) != 64:
                raise ValueError(f"{field} must be a SHA-256 hex digest")
            try:
                int(digest, 16)
            except ValueError as exc:
                raise ValueError(f"{field} must be a SHA-256 hex digest") from exc


def _split_policy_to_dict(policy: SplitPolicy) -> dict[str, Any]:
    return {
        "maximum_horizon_ms": policy.maximum_horizon_ms,
        "test_end": format_timestamp(policy.test_end),
        "train_end": format_timestamp(policy.train_end),
        "validation_end": format_timestamp(policy.validation_end),
    }


def frozen_bundle_to_dict(bundle: FrozenResearchBundle) -> dict[str, Any]:
    return {
        "bootstrap_repetitions": bundle.bootstrap_repetitions,
        "lead_lag_model": lead_lag_model_to_dict(bundle.lead_lag_model),
        "normal_return_model": normal_return_model_to_dict(bundle.normal_return_model),
        "numpy_version": np.__version__,
        "pipeline_version": RESEARCH_PIPELINE_VERSION,
        "random_seed": bundle.random_seed,
        "schema_version": "1",
        "split_policy": _split_policy_to_dict(bundle.split_policy),
        "training_inputs": {
            "control_returns_sha256": bundle.control_returns_sha256,
            "development_event_returns_sha256": bundle.development_event_returns_sha256,
        },
    }


def _finite_float(value: Any, *, field: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{field} must be a finite number")
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a finite number") from exc
    if not isfinite(parsed):
        raise ValueError(f"{field} must be a finite number")
    return parsed


def frozen_bundle_from_dict(record: dict[str, Any]) -> FrozenResearchBundle:
    """Validate and reconstruct a frozen bundle from canonical JSON data."""

    if record.get("schema_version") != "1":
        raise ValueError("frozen research bundle schema_version must be 1")
    try:
        split_record = record["split_policy"]
        policy = SplitPolicy(
            train_end=parse_timestamp(split_record["train_end"], field="train_end"),
            validation_end=parse_timestamp(
                split_record["validation_end"], field="validation_end"
            ),
            test_end=parse_timestamp(split_record["test_end"], field="test_end"),
            maximum_horizon_ms=int(split_record["maximum_horizon_ms"]),
        )
        normal_record = record["normal_return_model"]
        cells = tuple(
            NormalReturnCell(
                instrument=cell["instrument"],
                horizon_ms=int(cell["horizon_ms"]),
                expected_log_return=_finite_float(
                    cell["expected_log_return"], field="expected_log_return"
                ),
                control_count=int(cell["control_count"]),
            )
            for cell in normal_record["cells"]
        )
        normal_model = NormalReturnModel(
            fit_before=parse_timestamp(normal_record["fit_before"], field="fit_before"),
            cells=cells,
        )
        lead_record = record["lead_lag_model"]
        spec_record = lead_record["spec"]
        spec = LeadLagSpec(
            rate_instrument=spec_record["rate_instrument"],
            target_instrument=spec_record["target_instrument"],
            early_horizon_ms=int(spec_record["early_horizon_ms"]),
            late_horizon_ms=int(spec_record["late_horizon_ms"]),
        )
        coefficients = tuple(
            _finite_float(lead_record["coefficients"][name], field=f"coefficient.{name}")
            for name in FEATURE_NAMES
        )
        standard_errors = tuple(
            _finite_float(
                lead_record["standard_errors_hc1"][name],
                field=f"standard_error.{name}",
            )
            for name in FEATURE_NAMES
        )
        pvalues = tuple(
            _finite_float(lead_record["pvalues_normal_hc1"][name], field=f"pvalue.{name}")
            for name in FEATURE_NAMES
        )
        lead_model = LeadLagModel(
            spec=spec,
            coefficients=coefficients,
            standard_errors_hc1=standard_errors,
            pvalues_normal_hc1=pvalues,
            surprise_mean=_finite_float(lead_record["surprise_mean"], field="surprise_mean"),
            surprise_std=_finite_float(lead_record["surprise_std"], field="surprise_std"),
            training_event_count=int(lead_record["training_event_count"]),
            training_target_mean=_finite_float(
                lead_record["training_target_mean"], field="training_target_mean"
            ),
            training_rmse=_finite_float(
                lead_record["training_rmse"], field="training_rmse"
            ),
            design_condition_number=_finite_float(
                lead_record["design_condition_number"], field="design_condition_number"
            ),
        )
        return FrozenResearchBundle(
            split_policy=policy,
            normal_return_model=normal_model,
            lead_lag_model=lead_model,
            bootstrap_repetitions=int(record["bootstrap_repetitions"]),
            random_seed=int(record["random_seed"]),
            development_event_returns_sha256=record["training_inputs"][
                "development_event_returns_sha256"
            ],
            control_returns_sha256=record["training_inputs"]["control_returns_sha256"],
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"invalid frozen research bundle: {exc}") from exc


def load_frozen_bundle(path: Path) -> FrozenResearchBundle:
    import json

    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read frozen research bundle {path}: {exc}") from exc
    if not isinstance(record, dict):
        raise ValueError("frozen research bundle must contain one JSON object")
    return frozen_bundle_from_dict(record)


def _adjusted_tests(estimates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    pvalues = {
        f"{estimate['split']}|{estimate['instrument']}|{estimate['horizon_ms']}": estimate[
            "sign_flip_pvalue"
        ]
        for estimate in estimates
        if estimate["sign_flip_pvalue"] is not None
    }
    if not pvalues:
        return []
    return [
        {
            "adjusted_pvalue": result.adjusted_pvalue,
            "name": result.name,
            "raw_pvalue": result.raw_pvalue,
            "reject_at_0_05": result.reject,
        }
        for result in benjamini_hochberg(pvalues)
    ]


def fit_development_research(
    event_returns_path: Path,
    control_returns_path: Path,
    output_dir: Path,
    config: ResearchConfig,
) -> dict[str, Any]:
    """Fit on train and evaluate validation without permitting final-test rows."""

    archive_root = output_dir / "raw" / "sha256"
    event_digest, event_archive = archive_raw(event_returns_path, archive_root)
    control_digest, control_archive = archive_raw(control_returns_path, archive_root)
    events = load_event_returns(event_returns_path)
    controls = load_control_returns(control_returns_path)

    event_splits = {
        event.event_id: config.split_policy.assign_timestamp(event.released_at) for event in events
    }
    invalid_splits = sorted(
        {split for split in event_splits.values() if split not in ("train", "validation")}
    )
    if invalid_splits:
        raise ValueError(
            "development event file may contain only train/validation events; "
            f"found {invalid_splits}"
        )

    normal_model = fit_normal_return_model(
        controls,
        fit_before=config.split_policy.train_end,
        minimum_controls=config.minimum_controls,
    )
    abnormal = calculate_abnormal_returns(events, normal_model)
    estimates = run_event_study(
        abnormal,
        config.split_policy,
        bootstrap_repetitions=config.bootstrap_repetitions,
        random_seed=config.random_seed,
    )
    lead_lag_rows = build_lead_lag_rows(abnormal, config.split_policy, config.lead_lag_spec)
    lead_lag_model = fit_lead_lag_model(
        lead_lag_rows,
        config.lead_lag_spec,
        minimum_training_events=config.minimum_training_events,
    )
    validation = evaluate_lead_lag_model(lead_lag_model, lead_lag_rows)
    bundle = FrozenResearchBundle(
        split_policy=config.split_policy,
        normal_return_model=normal_model,
        lead_lag_model=lead_lag_model,
        bootstrap_repetitions=config.bootstrap_repetitions,
        random_seed=config.random_seed,
        development_event_returns_sha256=event_digest,
        control_returns_sha256=control_digest,
    )

    estimate_records = [event_study_estimate_to_dict(estimate) for estimate in estimates]
    event_study_report = {
        "estimates": estimate_records,
        "multiple_testing": _adjusted_tests(estimate_records),
        "normal_return_model": normal_return_model_to_dict(normal_model),
        "schema_version": "1",
        "test_split_accessed": False,
    }
    validation_report = {
        "lead_lag_model": lead_lag_model_to_dict(lead_lag_model),
        "schema_version": "1",
        "test_split_accessed": False,
        "validation": evaluation_metrics_to_dict(validation),
    }
    bundle_record = frozen_bundle_to_dict(bundle)

    payloads = {
        "event_study.json": f"{canonical_json(event_study_report)}\n",
        "frozen_model.json": f"{canonical_json(bundle_record)}\n",
        "validation.json": f"{canonical_json(validation_report)}\n",
    }
    for filename, payload in payloads.items():
        atomic_write_text(output_dir / filename, payload)

    manifest = {
        "configuration": {
            "bootstrap_repetitions": config.bootstrap_repetitions,
            "lead_lag_spec": lead_lag_model_to_dict(lead_lag_model)["spec"],
            "minimum_controls": config.minimum_controls,
            "minimum_training_events": config.minimum_training_events,
            "random_seed": config.random_seed,
            "split_policy": _split_policy_to_dict(config.split_policy),
        },
        "counts": {
            "control_returns": len(controls),
            "development_events": len(event_splits),
            "event_return_rows": len(events),
            "lead_lag_rows": len(lead_lag_rows),
        },
        "inputs": {
            "control_returns": {
                "archive": control_archive.relative_to(output_dir).as_posix(),
                "sha256": control_digest,
            },
            "event_returns": {
                "archive": event_archive.relative_to(output_dir).as_posix(),
                "sha256": event_digest,
            },
        },
        "numpy_version": np.__version__,
        "outputs": {
            filename: {"sha256": sha256_bytes(payload.encode("utf-8"))}
            for filename, payload in sorted(payloads.items())
        },
        "pipeline_version": RESEARCH_PIPELINE_VERSION,
        "schema_version": "1",
        "test_split_accessed": False,
    }
    atomic_write_text(output_dir / "research_manifest.json", f"{canonical_json(manifest)}\n")
    return manifest


def evaluate_final_test(
    test_event_returns_path: Path,
    frozen_bundle_path: Path,
    output_path: Path,
    *,
    acknowledge_test_access: bool,
) -> dict[str, Any]:
    """Evaluate the isolated test file only after explicit acknowledgement."""

    if not acknowledge_test_access:
        raise ValueError("final test access requires acknowledge_test_access=True")
    if output_path.exists():
        raise ValueError(
            f"final test report already exists and will not be overwritten: {output_path}"
        )
    bundle = load_frozen_bundle(frozen_bundle_path)
    events = load_event_returns(test_event_returns_path)
    event_splits = {
        event.event_id: bundle.split_policy.assign_timestamp(event.released_at) for event in events
    }
    invalid = sorted({split for split in event_splits.values() if split != "test"})
    if invalid:
        raise ValueError(f"final-test event file contains non-test splits: {invalid}")

    abnormal = calculate_abnormal_returns(events, bundle.normal_return_model)
    estimates = run_event_study(
        abnormal,
        bundle.split_policy,
        included_splits=("test",),
        allow_test=True,
        bootstrap_repetitions=bundle.bootstrap_repetitions,
        random_seed=bundle.random_seed,
    )
    rows = build_lead_lag_rows(abnormal, bundle.split_policy, bundle.lead_lag_model.spec)
    evaluation = evaluate_lead_lag_model(
        bundle.lead_lag_model,
        rows,
        split="test",
        allow_test=True,
    )
    estimate_records = [event_study_estimate_to_dict(estimate) for estimate in estimates]
    report = {
        "event_study": {
            "estimates": estimate_records,
            "multiple_testing": _adjusted_tests(estimate_records),
        },
        "frozen_model_sha256": sha256_file(frozen_bundle_path),
        "lead_lag_evaluation": evaluation_metrics_to_dict(evaluation),
        "schema_version": "1",
        "test_event_returns_sha256": sha256_file(test_event_returns_path),
        "test_split_accessed": True,
    }
    atomic_write_text(output_path, f"{canonical_json(report)}\n")
    return report
