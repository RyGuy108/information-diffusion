"""Run matched Python/C++ alignment benchmarks and verify comparable output."""

from __future__ import annotations

import argparse
import json
import platform
import subprocess
from pathlib import Path
from typing import Any

from benchmarks.benchmark_alignment import run_benchmark
from information_diffusion.storage import atomic_write_text, canonical_json


def build_comparison(
    python_report: dict[str, Any], cpp_report: dict[str, Any]
) -> dict[str, Any]:
    if python_report["workload"] != cpp_report["workload"]:
        raise ValueError("Python and C++ benchmark workloads differ")
    if python_report["checksum"] != cpp_report["checksum"]:
        raise ValueError("Python and C++ benchmark checksums differ")
    python_measurements = python_report["measurements"]
    cpp_measurements = cpp_report["measurements"]
    return {
        "checks": {
            "checksum_equal": True,
            "workload_equal": True,
        },
        "cpp": cpp_report,
        "environment": {
            "machine": platform.machine(),
            "platform": platform.platform(),
        },
        "python": python_report,
        "ratios": {
            "alignment_speedup": python_measurements["alignment_median_ms"]
            / cpp_measurements["alignment_median_ms"],
            "index_build_speedup": python_measurements["index_build_median_ms"]
            / cpp_measurements["index_build_median_ms"],
            "throughput_speedup": cpp_measurements["samples_per_second"]
            / python_measurements["samples_per_second"],
        },
        "schema_version": "1",
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--quote-count", type=int, default=200_000)
    parser.add_argument("--event-count", type=int, default=1_000)
    parser.add_argument("--repetitions", type=int, default=21)
    parser.add_argument(
        "--horizons-ms", nargs="+", type=int, default=(0, 100, 250, 500, 1000, 5000)
    )
    parser.add_argument("--output", type=Path)
    arguments = parser.parse_args()
    horizons = tuple(arguments.horizons_ms)
    python_report = run_benchmark(
        quote_count=arguments.quote_count,
        event_count=arguments.event_count,
        quote_interval_us=100,
        horizons_ms=horizons,
        repetitions=arguments.repetitions,
    )
    completed = subprocess.run(
        (
            str(arguments.binary),
            "benchmark",
            str(arguments.quote_count),
            str(arguments.event_count),
            str(arguments.repetitions),
            ",".join(str(value) for value in horizons),
        ),
        check=True,
        capture_output=True,
        text=True,
        timeout=60,
    )
    cpp_report = json.loads(completed.stdout)
    report = build_comparison(python_report, cpp_report)
    payload = f"{canonical_json(report)}\n"
    if arguments.output is not None:
        atomic_write_text(arguments.output, payload)
    print(payload, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
