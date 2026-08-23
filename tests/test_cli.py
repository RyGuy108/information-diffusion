import json
from pathlib import Path

from information_diffusion.cli import main

FIXTURES = Path(__file__).parent / "fixtures"


def test_build_command_writes_artifacts(tmp_path: Path, capsys: object) -> None:
    output = tmp_path / "output"

    exit_code = main(
        [
            "build",
            "--events",
            str(FIXTURES / "events.jsonl"),
            "--quotes",
            str(FIXTURES / "quotes.csv"),
            "--output-dir",
            str(output),
            "--instruments",
            "ZT_SYNTH",
            "ES_SYNTH",
            "--horizons-ms",
            "0",
            "250",
            "5000",
            "--freshness-ms",
            "1000",
        ]
    )

    assert exit_code == 0
    assert (output / "manifest.json").exists()
    captured = capsys.readouterr()  # type: ignore[attr-defined]
    assert json.loads(captured.out)["aligned_paths"] == 2


def test_build_command_returns_nonzero_for_invalid_configuration(tmp_path: Path) -> None:
    exit_code = main(
        [
            "build",
            "--events",
            str(FIXTURES / "events.jsonl"),
            "--quotes",
            str(FIXTURES / "quotes.csv"),
            "--output-dir",
            str(tmp_path / "output"),
            "--instruments",
            "ES_SYNTH",
            "--horizons-ms",
            "250",
            "0",
            "--freshness-ms",
            "1000",
        ]
    )

    assert exit_code == 2


def test_audit_command_writes_quality_report(tmp_path: Path) -> None:
    output = tmp_path / "audit.json"

    exit_code = main(
        [
            "audit",
            "--events",
            str(FIXTURES / "events.jsonl"),
            "--quotes",
            str(FIXTURES / "quotes.csv"),
            "--output",
            str(output),
            "--instruments",
            "ZT_SYNTH",
            "ZN_SYNTH",
            "ES_SYNTH",
            "--event-window-ms",
            "5000",
            "--freshness-ms",
            "1000",
        ]
    )

    assert exit_code == 0
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["coverage"]["complete_paths"] == 3
    assert report["receive_timestamp_fraction"] == 0.0


def test_contract_selection_command_writes_point_in_time_mapping(
    tmp_path: Path,
) -> None:
    output = tmp_path / "contracts"

    exit_code = main(
        [
            "select-contracts",
            "--events",
            str(FIXTURES / "events.jsonl"),
            "--contracts",
            str(FIXTURES / "contracts.csv"),
            "--output-dir",
            str(output),
            "--product",
            "ES",
        ]
    )

    assert exit_code == 0
    selections = (output / "contract_selections.csv").read_text(encoding="utf-8")
    assert "ESH25" in selections
    assert (output / "contract_manifest.json").exists()


def test_research_cli_separates_development_from_test(tmp_path: Path) -> None:
    inputs = tmp_path / "inputs"
    development = tmp_path / "development"
    assert main(["generate-research-fixture", "--output-dir", str(inputs)]) == 0

    fit_exit = main(
        [
            "fit-research",
            "--event-returns",
            str(inputs / "development_event_returns.csv"),
            "--control-returns",
            str(inputs / "control_returns.csv"),
            "--output-dir",
            str(development),
            "--train-end",
            "2021-01-01T00:00:00Z",
            "--validation-end",
            "2021-07-01T00:00:00Z",
            "--test-end",
            "2021-11-01T00:00:00Z",
            "--rate-instrument",
            "ZT_SYNTH",
            "--target-instrument",
            "ES_SYNTH",
            "--bootstrap-repetitions",
            "100",
        ]
    )

    assert fit_exit == 0
    assert (development / "frozen_model.json").exists()
    test_arguments = [
        "evaluate-test",
        "--event-returns",
        str(inputs / "final_test_event_returns.csv"),
        "--frozen-model",
        str(development / "frozen_model.json"),
        "--output",
        str(tmp_path / "test_report.json"),
    ]
    assert main(test_arguments) == 2
    assert main([*test_arguments, "--acknowledge-test-access"]) == 0
