"""Command-line boundary for reproducible dataset builds."""

from __future__ import annotations

import argparse
import logging
from collections.abc import Sequence
from pathlib import Path

from information_diffusion.alignment import AlignmentConfig
from information_diffusion.audit import AuditConfig, build_quality_audit
from information_diffusion.contract_pipeline import build_contract_selections
from information_diffusion.contracts import ContractSelectionConfig
from information_diffusion.domain import parse_timestamp
from information_diffusion.events import load_events
from information_diffusion.execution import ExecutionConfig, InstrumentExecutionSpec
from information_diffusion.execution_pipeline import SimulationConfig, run_validation_simulation
from information_diffusion.lead_lag import LeadLagSpec
from information_diffusion.pipeline import BuildConfig, build_dataset
from information_diffusion.quotes import load_quotes
from information_diffusion.research_pipeline import (
    ResearchConfig,
    evaluate_final_test,
    fit_development_research,
)
from information_diffusion.splits import SplitPolicy
from information_diffusion.storage import atomic_write_text, canonical_json, sha256_file
from information_diffusion.synthetic import write_execution_fixture, write_research_fixture
from information_diffusion.walk_forward import run_walk_forward_validation_simulation

LOGGER = logging.getLogger("information_diffusion")


def _add_simulation_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--instrument", required=True)
    parser.add_argument("--tick-size", type=float, required=True)
    parser.add_argument("--contract-multiplier", type=float, required=True)
    parser.add_argument("--fee-per-contract-per-side", type=float, required=True)
    parser.add_argument("--feature-receive-latency-us", type=int, required=True)
    parser.add_argument("--computation-latency-us", type=int, required=True)
    parser.add_argument("--order-latency-us", type=int, required=True)
    parser.add_argument("--observed-quote-max-age-us", type=int, required=True)
    parser.add_argument("--max-contracts", type=int, required=True)
    parser.add_argument("--max-displayed-participation", type=float, required=True)
    parser.add_argument("--max-gross-notional", type=float, required=True)
    parser.add_argument("--maximum-cumulative-loss", type=float, required=True)
    parser.add_argument("--slippage-ticks-per-side", type=float, required=True)
    parser.add_argument("--depth-penalty-ticks", type=float, required=True)
    parser.add_argument("--edge-buffer-ticks", type=float, default=0.0)
    parser.add_argument("--sensitivity-order-latencies-us", nargs="+", type=int, required=True)
    parser.add_argument("--sensitivity-slippage-ticks", nargs="+", type=float, required=True)


def _simulation_config(arguments: argparse.Namespace) -> SimulationConfig:
    return SimulationConfig(
        instrument=InstrumentExecutionSpec(
            instrument=arguments.instrument,
            tick_size=arguments.tick_size,
            contract_multiplier=arguments.contract_multiplier,
            fee_per_contract_per_side=arguments.fee_per_contract_per_side,
        ),
        execution=ExecutionConfig(
            computation_latency_us=arguments.computation_latency_us,
            order_latency_us=arguments.order_latency_us,
            observed_quote_max_age_us=arguments.observed_quote_max_age_us,
            max_contracts=arguments.max_contracts,
            max_displayed_participation=arguments.max_displayed_participation,
            max_gross_notional=arguments.max_gross_notional,
            maximum_cumulative_loss=arguments.maximum_cumulative_loss,
            slippage_ticks_per_side=arguments.slippage_ticks_per_side,
            depth_penalty_ticks=arguments.depth_penalty_ticks,
            edge_buffer_ticks=arguments.edge_buffer_ticks,
        ),
        assumed_feature_receive_latency_us=arguments.feature_receive_latency_us,
        sensitivity_order_latencies_us=tuple(arguments.sensitivity_order_latencies_us),
        sensitivity_slippage_ticks=tuple(arguments.sensitivity_slippage_ticks),
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="information-diffusion")
    parser.add_argument(
        "--log-level",
        choices=("DEBUG", "INFO", "WARNING", "ERROR"),
        default="INFO",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    build = subparsers.add_parser("build", help="build deterministic aligned event paths")
    build.add_argument("--events", type=Path, required=True)
    build.add_argument("--quotes", type=Path, required=True)
    build.add_argument("--output-dir", type=Path, required=True)
    build.add_argument("--instruments", nargs="+", required=True)
    build.add_argument("--horizons-ms", nargs="+", type=int, required=True)
    build.add_argument("--freshness-ms", type=int, required=True)
    build.add_argument("--half-life-sustain-samples", type=int, default=2)
    build.add_argument("--min-terminal-move-ticks-x2", type=int, default=2)

    audit = subparsers.add_parser("audit", help="audit normalized event and quote inputs")
    audit.add_argument("--events", type=Path, required=True)
    audit.add_argument("--quotes", type=Path, required=True)
    audit.add_argument("--output", type=Path, required=True)
    audit.add_argument("--instruments", nargs="+", required=True)
    audit.add_argument("--event-window-ms", type=int, default=60_000)
    audit.add_argument("--freshness-ms", type=int, default=1_000)
    audit.add_argument("--coevent-exclusion-ms", type=int, default=60_000)

    contracts = subparsers.add_parser(
        "select-contracts",
        help="select point-in-time eligible futures contracts for each event",
    )
    contracts.add_argument("--events", type=Path, required=True)
    contracts.add_argument("--contracts", type=Path, required=True)
    contracts.add_argument("--output-dir", type=Path, required=True)
    contracts.add_argument("--product", required=True)
    contracts.add_argument("--minimum-days-to-last-trade", type=int, default=5)
    contracts.add_argument("--minimum-days-to-first-notice", type=int, default=5)

    generate = subparsers.add_parser(
        "generate-research-fixture",
        help="write deterministic synthetic development and isolated test panels",
    )
    generate.add_argument("--output-dir", type=Path, required=True)

    research = subparsers.add_parser(
        "fit-research",
        help="fit training models and evaluate validation without reading final-test data",
    )
    research.add_argument("--event-returns", type=Path, required=True)
    research.add_argument("--control-returns", type=Path, required=True)
    research.add_argument("--output-dir", type=Path, required=True)
    research.add_argument("--train-end", required=True)
    research.add_argument("--validation-end", required=True)
    research.add_argument("--test-end", required=True)
    research.add_argument("--maximum-horizon-ms", type=int, default=5_000)
    research.add_argument("--rate-instrument", required=True)
    research.add_argument("--target-instrument", required=True)
    research.add_argument("--early-horizon-ms", type=int, default=250)
    research.add_argument("--late-horizon-ms", type=int, default=5_000)
    research.add_argument("--minimum-controls", type=int, default=5)
    research.add_argument("--minimum-training-events", type=int, default=8)
    research.add_argument("--bootstrap-repetitions", type=int, default=2_000)
    research.add_argument("--random-seed", type=int, default=0)

    final_test = subparsers.add_parser(
        "evaluate-test",
        help="explicitly open the isolated final-test panel once against a frozen model",
    )
    final_test.add_argument("--event-returns", type=Path, required=True)
    final_test.add_argument("--frozen-model", type=Path, required=True)
    final_test.add_argument("--output", type=Path, required=True)
    final_test.add_argument("--acknowledge-test-access", action="store_true")

    execution_fixture = subparsers.add_parser(
        "generate-execution-fixture",
        help="write synthetic event-scoped execution quotes for a research panel",
    )
    execution_fixture.add_argument("--event-returns", type=Path, required=True)
    execution_fixture.add_argument("--output", type=Path, required=True)
    execution_fixture.add_argument("--target-instrument", default="ES_SYNTH")
    execution_fixture.add_argument("--early-horizon-ms", type=int, default=250)
    execution_fixture.add_argument("--late-horizon-ms", type=int, default=5_000)

    simulation = subparsers.add_parser(
        "simulate-validation",
        help="run a costed quote-based simulation on frozen validation predictions",
    )
    simulation.add_argument("--event-returns", type=Path, required=True)
    simulation.add_argument("--frozen-model", type=Path, required=True)
    simulation.add_argument("--execution-quotes", type=Path, required=True)
    simulation.add_argument("--output-dir", type=Path, required=True)
    _add_simulation_arguments(simulation)

    walk_forward = subparsers.add_parser(
        "simulate-walk-forward-validation",
        help="refit before each validation event and run the quote-based simulation",
    )
    walk_forward.add_argument("--event-returns", type=Path, required=True)
    walk_forward.add_argument("--control-returns", type=Path, required=True)
    walk_forward.add_argument("--frozen-model", type=Path, required=True)
    walk_forward.add_argument("--execution-quotes", type=Path, required=True)
    walk_forward.add_argument("--output-dir", type=Path, required=True)
    _add_simulation_arguments(walk_forward)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    arguments = parser.parse_args(argv)
    logging.basicConfig(level=arguments.log_level, format="%(levelname)s %(message)s")

    try:
        if arguments.command == "build":
            alignment = AlignmentConfig(
                horizons_ms=tuple(arguments.horizons_ms),
                freshness_ms=arguments.freshness_ms,
                half_life_sustain_samples=arguments.half_life_sustain_samples,
                min_terminal_move_ticks_x2=arguments.min_terminal_move_ticks_x2,
            )
            config = BuildConfig(instruments=tuple(arguments.instruments), alignment=alignment)
            manifest = build_dataset(
                arguments.events,
                arguments.quotes,
                arguments.output_dir,
                config,
            )
            print(canonical_json(manifest["counts"]))
            return 0

        if arguments.command == "audit":
            report = build_quality_audit(
                load_events(arguments.events),
                load_quotes(arguments.quotes),
                AuditConfig(
                    expected_instruments=tuple(arguments.instruments),
                    event_window_ms=arguments.event_window_ms,
                    freshness_ms=arguments.freshness_ms,
                    coevent_exclusion_ms=arguments.coevent_exclusion_ms,
                ),
            )
            report["inputs"] = {
                "events_sha256": sha256_file(arguments.events),
                "quotes_sha256": sha256_file(arguments.quotes),
            }
            atomic_write_text(arguments.output, f"{canonical_json(report)}\n")
            print(canonical_json(report["coverage"]))
            return 0

        if arguments.command == "select-contracts":
            manifest = build_contract_selections(
                arguments.events,
                arguments.contracts,
                arguments.output_dir,
                ContractSelectionConfig(
                    product=arguments.product,
                    minimum_days_to_last_trade=arguments.minimum_days_to_last_trade,
                    minimum_days_to_first_notice=arguments.minimum_days_to_first_notice,
                ),
            )
            print(canonical_json(manifest["counts"]))
            return 0

        if arguments.command == "generate-research-fixture":
            paths = write_research_fixture(arguments.output_dir)
            print(canonical_json({name: path.name for name, path in sorted(paths.items())}))
            return 0

        if arguments.command == "fit-research":
            split_policy = SplitPolicy(
                train_end=parse_timestamp(arguments.train_end, field="train_end"),
                validation_end=parse_timestamp(
                    arguments.validation_end, field="validation_end"
                ),
                test_end=parse_timestamp(arguments.test_end, field="test_end"),
                maximum_horizon_ms=arguments.maximum_horizon_ms,
            )
            research_config = ResearchConfig(
                split_policy=split_policy,
                lead_lag_spec=LeadLagSpec(
                    rate_instrument=arguments.rate_instrument,
                    target_instrument=arguments.target_instrument,
                    early_horizon_ms=arguments.early_horizon_ms,
                    late_horizon_ms=arguments.late_horizon_ms,
                ),
                minimum_controls=arguments.minimum_controls,
                minimum_training_events=arguments.minimum_training_events,
                bootstrap_repetitions=arguments.bootstrap_repetitions,
                random_seed=arguments.random_seed,
            )
            manifest = fit_development_research(
                arguments.event_returns,
                arguments.control_returns,
                arguments.output_dir,
                research_config,
            )
            print(canonical_json(manifest["counts"]))
            return 0

        if arguments.command == "evaluate-test":
            report = evaluate_final_test(
                arguments.event_returns,
                arguments.frozen_model,
                arguments.output,
                acknowledge_test_access=arguments.acknowledge_test_access,
            )
            print(canonical_json(report["lead_lag_evaluation"]))
            return 0

        if arguments.command == "generate-execution-fixture":
            path = write_execution_fixture(
                arguments.event_returns,
                arguments.output,
                target_instrument=arguments.target_instrument,
                early_horizon_ms=arguments.early_horizon_ms,
                late_horizon_ms=arguments.late_horizon_ms,
            )
            print(canonical_json({"execution_quotes": path.name}))
            return 0

        if arguments.command == "simulate-validation":
            manifest = run_validation_simulation(
                arguments.event_returns,
                arguments.frozen_model,
                arguments.execution_quotes,
                arguments.output_dir,
                _simulation_config(arguments),
            )
            print(canonical_json(manifest["counts"]))
            return 0

        if arguments.command == "simulate-walk-forward-validation":
            manifest = run_walk_forward_validation_simulation(
                arguments.event_returns,
                arguments.control_returns,
                arguments.frozen_model,
                arguments.execution_quotes,
                arguments.output_dir,
                _simulation_config(arguments),
            )
            print(canonical_json(manifest["counts"]))
            return 0
    except (OSError, RuntimeError, ValueError) as exc:
        LOGGER.error("%s failed: %s", arguments.command, exc)
        return 2

    parser.error(f"unsupported command {arguments.command!r}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
