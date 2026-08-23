# Reference Release Evidence

Verification snapshot: 2026-08-22, version 0.1.0.

## Automated checks

- Ruff completed with no findings.
- Pytest completed with 61 passing tests.
- The C++20 replay kernel compiled with `-Wall -Wextra -Wpedantic`; its success and negative-path
  tests passed.
- Cross-language parity matched two event paths and eight samples field by field.
- The editable install, console entry point, isolated source distribution, Python wheel, and a
  separate wheel import were verified.
- All local Markdown links resolve.

## Deterministic workflow evidence

Two consecutive portfolio-demo builds produced identical manifest digests:

| Artifact | SHA-256 |
| --- | --- |
| Contract selection manifest | `7d29197110cb720159747296ebd939bf719a6252a8f6e243d5f20e0991be2464` |
| Development research manifest | `6b9994a8f4eaf7d87425cace88fe3945988e443d4096f2af9f97dfd004c9f073` |
| Static execution manifest | `f05a77c4283fd3c318cb9a28ab0e436617e97310289cae1e67d1c914220b12b2` |
| Walk-forward manifest | `babf63f8ee2147769a2f1da5d6f25686a02e87020f7271757d5a3754710ac1a1` |

Build-package hashes are not advertised as reproducible because standard archive/wheel metadata can
contain build-specific timestamps. Determinism claims apply to the canonical research artifacts.

## Performance evidence

The matched benchmark report verified identical workloads and checksum before calculating ratios.
The captured local result is
[`benchmarks/results/arm64_2026-08-22.json`](../benchmarks/results/arm64_2026-08-22.json).
Its approximately 30x alignment-throughput and 9.9x index-build ratios are synthetic local
microbenchmark results, not end-to-end trading latency.

## Research status

No final-test market claim was made. Synthetic validation P&L exists only to exercise causal
prediction timing, quote fills, costs, risk limits, and sensitivity handling. The real empirical
extension remains blocked by the documented data-source feasibility gate.
