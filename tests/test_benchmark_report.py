import pytest

from benchmarks.compare_alignment import build_comparison


def report(*, checksum: int, alignment_ms: float, index_ms: float) -> dict[str, object]:
    return {
        "checksum": checksum,
        "measurements": {
            "alignment_median_ms": alignment_ms,
            "index_build_median_ms": index_ms,
            "samples_per_second": 1000.0 / alignment_ms,
        },
        "workload": {"events": 10},
    }


def test_comparison_requires_equal_work_and_checksum() -> None:
    python = report(checksum=7, alignment_ms=20.0, index_ms=70.0)
    cpp = report(checksum=7, alignment_ms=1.0, index_ms=10.0)

    comparison = build_comparison(python, cpp)

    assert comparison["ratios"] == {
        "alignment_speedup": 20.0,
        "index_build_speedup": 7.0,
        "throughput_speedup": 20.0,
    }
    with pytest.raises(ValueError, match="checksums"):
        build_comparison(python, report(checksum=8, alignment_ms=1.0, index_ms=10.0))
