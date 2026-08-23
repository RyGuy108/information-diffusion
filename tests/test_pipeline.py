import json
from pathlib import Path

from information_diffusion.alignment import AlignmentConfig
from information_diffusion.pipeline import BuildConfig, build_dataset
from information_diffusion.storage import sha256_file

FIXTURES = Path(__file__).parent / "fixtures"


def fixture_config(*instruments: str) -> BuildConfig:
    return BuildConfig(
        instruments=tuple(instruments),
        alignment=AlignmentConfig(
            horizons_ms=(0, 100, 250, 500, 1000, 5000),
            freshness_ms=1000,
            half_life_sustain_samples=2,
        ),
    )


def test_build_is_deterministic_and_archives_exact_sources(tmp_path: Path) -> None:
    output = tmp_path / "output"
    config = fixture_config("ZT_SYNTH", "ES_SYNTH", "ZN_SYNTH")

    first = build_dataset(
        FIXTURES / "events.jsonl", FIXTURES / "quotes.csv", output, config
    )
    first_paths = (output / "aligned_paths.jsonl").read_bytes()
    first_manifest = (output / "manifest.json").read_bytes()
    second = build_dataset(
        FIXTURES / "events.jsonl", FIXTURES / "quotes.csv", output, config
    )

    assert first == second
    assert (output / "aligned_paths.jsonl").read_bytes() == first_paths
    assert (output / "manifest.json").read_bytes() == first_manifest
    assert first["counts"] == {
        "aligned_paths": 3,
        "attempted_paths": 3,
        "events": 1,
        "missing_samples": 0,
        "quotes": 21,
        "rejected_paths": 0,
        "rejections_by_reason": {},
    }
    for input_record in first["inputs"].values():
        archived = output / input_record["archive"]
        assert sha256_file(archived) == input_record["sha256"]
    assert first["outputs"]["aligned_paths"]["sha256"] == sha256_file(
        output / "aligned_paths.jsonl"
    )


def test_missing_instrument_is_audited_without_dropping_valid_path(tmp_path: Path) -> None:
    output = tmp_path / "output"

    manifest = build_dataset(
        FIXTURES / "events.jsonl",
        FIXTURES / "quotes.csv",
        output,
        fixture_config("ES_SYNTH", "MISSING"),
    )

    assert manifest["counts"]["aligned_paths"] == 1
    assert manifest["counts"]["rejections_by_reason"] == {"missing_baseline": 1}
    rejection = json.loads((output / "rejections.jsonl").read_text(encoding="utf-8"))
    assert rejection["event_id"] == "cpi-synthetic-2025-01"
    assert rejection["instrument"] == "MISSING"
    assert rejection["reason"] == "missing_baseline"

