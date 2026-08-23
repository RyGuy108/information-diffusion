# Performance Evidence

## Profile-first decision

The reference benchmark separates quote-index construction from event alignment. Profiling showed
that index grouping/sorting dominated the measured Python pipeline. An attempted fast path that
first checked whether every stream was already ordered made median index construction slower, so it
was reverted. No optimization claim is retained for that change.

## Reproducible workload

Measured on 2026-08-22 using Apple Silicon `arm64`, macOS 26.5.2, Python 3.14.7, and Apple clang
21.0.0. Both implementations used 200,000 synthetic quotes at 100-microsecond intervals, 1,000
events, six horizons (`0, 100, 250, 500, 1000, 5000` ms), and 21 repetitions. Reported times are
medians and include the first repetition. Workload construction is outside the reported sections.

| Kernel | Index build median | Alignment median | Aligned samples/second |
| --- | ---: | ---: | ---: |
| Python reference | 69.018 ms | 20.991 ms | 285,839 |
| C++20 SoA | 7.000 ms | 0.699 ms | 8,586,246 |
| Measured ratio | 9.9x | 30.0x | 30.0x |

Both runs produced the exact aggregate checksum `12,856,936,680`. A separate fixture parity test
compares strict baseline selection, missingness, selected sequence, doubled midpoint, and half-life
field by field. The exact captured JSON is stored in
[`benchmarks/results/arm64_2026-08-22.json`](../benchmarks/results/arm64_2026-08-22.json).

## Commands

```bash
PYTHONPATH=src python benchmarks/benchmark_alignment.py \
  --quote-count 200000 --event-count 1000 --repetitions 21
cpp/build/replay_cli benchmark 200000 1000 21 0,100,250,500,1000,5000
PYTHONPATH=src python benchmarks/verify_cpp_parity.py \
  --binary cpp/build/replay_cli
make benchmark-report
```

## Interpretation and limits

The C++ kernel holds the binary-search algorithm constant and changes representation/runtime: it
uses contiguous vectors for timestamps, sequences, prices, and sizes. This is a local synthetic
microbenchmark, not an end-to-end feed-handler latency result. It excludes parsing, disk I/O,
networking, allocator instrumentation, tail-latency distributions, and peak-memory comparison.
Results should be rerun on representative multi-instrument event days before choosing the next
optimization.
