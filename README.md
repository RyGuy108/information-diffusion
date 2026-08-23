# Information Diffusion Lab

A point-in-time market-microstructure research system for measuring how scheduled public
information propagates across liquid futures markets.

The frozen first experiment studies CPI releases and asks whether the earliest response in
Treasury futures contains incremental information about the subsequent response in E-mini S&P 500
futures. The current implementation uses synthetic data only. It establishes strict timestamped
data contracts, deterministic event alignment, provider-neutral quality audits, control-adjusted
event studies, and a leakage-aware lead-lag baseline before any real-data or trading claim.

## Quick start

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
make verify
make portfolio-demo
make benchmark-report
make package
```

The first fixture build writes an aligned event-path dataset under `outputs/fixture/`. The research
fixture creates separate development and final-test inputs, then fits only the development input.
Its frozen model, event study, validation report, raw archives, and manifest appear under
`outputs/research-fixture/development/`.

The final-test file is not opened by `make research-fixture`. Test evaluation requires a distinct,
deliberate command:

```bash
information-diffusion evaluate-test \
  --event-returns outputs/research-fixture/inputs/final_test_event_returns.csv \
  --frozen-model outputs/research-fixture/development/frozen_model.json \
  --output outputs/research-fixture/final_test_report.json \
  --acknowledge-test-access
```

That command should be run only after the model specification and development decisions are frozen.

`make portfolio-demo` builds aligned paths, point-in-time contract selections, causal validation
predictions, expanding-window refits, delayed executable fills, cost/risk reports, and deterministic
manifests. It deliberately uses only six synthetic validation events; its P&L is a software fixture,
not a research result.

The matched profiled replay report can be reproduced with:

```bash
make benchmark-report
```

The two kernels must pass `make cpp-parity` before their timings are compared.

See:

- [`docs/PROJECT_CHARTER.md`](docs/PROJECT_CHARTER.md)
- [`docs/DATA_CONTRACT.md`](docs/DATA_CONTRACT.md)
- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)
- [`docs/DATA_SOURCE_FEASIBILITY.md`](docs/DATA_SOURCE_FEASIBILITY.md)
- [`docs/MILESTONES.md`](docs/MILESTONES.md)
- [`docs/RESEARCH_METHOD.md`](docs/RESEARCH_METHOD.md)
- [`docs/EXECUTION_MODEL.md`](docs/EXECUTION_MODEL.md)
- [`docs/PERFORMANCE.md`](docs/PERFORMANCE.md)
- [`docs/ML_GATE.md`](docs/ML_GATE.md)
- [`docs/PROJECT_STATUS.md`](docs/PROJECT_STATUS.md)
- [`docs/REAL_DATA_RUNBOOK.md`](docs/REAL_DATA_RUNBOOK.md)
- [`docs/PORTFOLIO_GUIDE.md`](docs/PORTFOLIO_GUIDE.md)
- [`docs/RELEASE_EVIDENCE.md`](docs/RELEASE_EVIDENCE.md)
