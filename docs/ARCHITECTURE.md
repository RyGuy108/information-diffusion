# Architecture

## Design principles

1. Timing correctness belongs in immutable domain objects and alignment interfaces.
2. Provider-specific representations stop at ingestion adapters.
3. Raw source bytes are immutable and content-addressed.
4. Event study, statistical inference, strategy, risk, and execution remain separate.
5. The first implementation favors obvious, testable Python over premature optimization.
6. The C++20 replay kernel must match reference artifacts before performance comparisons.

## Current vertical slice

```text
event JSONL ── strict validation ── content-addressed archive ──┐
                                                               │
quote CSV ─── strict validation ── content-addressed archive ──┼─ event alignment
                                                               │        │
                                                               │        ▼
                                                               │  aligned paths JSONL
                                                               │        │
                                                               └────────┴─ manifest JSON
```

The alignment operation is an as-of lookup: it uses the latest quote no later than each target
timestamp. It never interpolates from a future observation.

## Initial module responsibilities

| Module | Responsibility |
| --- | --- |
| `domain.py` | Immutable event, quote, sample, and path records with invariants |
| `events.py` | Strict event JSONL parsing |
| `quotes.py` | Strict quote CSV parsing and stream-order validation |
| `alignment.py` | As-of event-time sampling and reference half-life calculation |
| `storage.py` | Canonical serialization, hashing, atomic writes, and raw archives |
| `pipeline.py` | Deterministic orchestration, rejection audit, and manifest creation |
| `cli.py` | Reproducible command and logging boundary |
| `audit.py` | Sequence, latency, co-event, staleness, and event-window coverage audits |
| `contracts.py` | Strict lifecycle metadata and causal front-contract selection |
| `contract_pipeline.py` | Deterministic selection artifacts, hashes, and raw archives |
| `splits.py` | Frozen chronological boundaries and horizon-overlap purging |
| `research_data.py` | Strict event-return and non-event-control interchange parsing |
| `event_study.py` | Frozen control medians, abnormal returns, bootstrap, and sign-flip tests |
| `lead_lag.py` | Primary event-level regression, HC1 inference, and FDR adjustment |
| `research_pipeline.py` | Separate development fitting and gated final-test evaluation |
| `execution_data.py` | Frozen prediction and event-scoped executable-quote boundaries |
| `execution.py` | Causal quote lookup, fills, costs, sizing, risk, and sensitivity analysis |
| `execution_pipeline.py` | Validation-only prediction generation and deterministic reports |
| `walk_forward.py` | Expanding-window refits before each validation release |
| `cpp/` | Reference-parity C++20 alignment kernel and benchmark CLI |
| `benchmarks/` | Reproducible Python benchmark and cross-language parity harness |

## Prediction and execution boundary

```text
frozen boundary + matching development/control panels
                    │
                    ├─ static validation model
                    └─ expanding refit before each validation release
                                      │
                                      ▼
                       serialized predictions.csv
                    │  explicit signal_available_at
                    ▼
 event-scoped quotes observed by receive time
                    │  computation + routing latency
                    ▼
         bid/ask fills and cost ledger ── execution report + manifest
```

The simulator consumes serialized predictions and never imports model-fitting code. Prediction
generation remains in the orchestration layer, reloads the serialized boundary, and is limited to
validation events. Walk-forward fitting consumes late targets only from earlier releases; the
current release is converted through a separate early-only feature type. This prevents the
execution engine from refitting or choosing features from realized fills.

A statistical model must consume aligned data rather than select its own quotes. A simulator must
consume frozen predictions rather than import training code.

## Research access boundary

```text
historical controls ────────┐
                            ├─ fit normal returns ─┐
development events only ───┘                      ├─ event study + lead-lag fit
                                                   │
                                                   ▼
                                             frozen_model.json
                                                   │
isolated final-test events ─ explicit acknowledgement ─ final_test_report.json
```

The normal-return model, surprise scaling, regression coefficients, and training-mean benchmark are
stored in the frozen bundle. Final-test evaluation does not refit any of them.

## Complexity and future performance path

The Python reference groups and sorts quotes by instrument, then performs a backward-looking binary
search for each requested horizon. Index construction is `O(N log N)` and each event/instrument path
costs `O(H log N_i)`, where `H` is the horizon count and `N_i` is that instrument's quote count.

The first C++20 kernel deliberately preserves this algorithm while using integer nanoseconds,
integer ticks, contiguous structure-of-arrays storage, and binary search. Holding the algorithm
constant makes the language/layout comparison interpretable. A later monotonic-cursor replay could
approach `O(N + E*H)` for already ordered event-day work, but it is not justified by the synthetic
fixture. Parallelism should begin across event days; ordering within one market stream remains
deterministic.

Optimization claims require profiles, identical reference outputs, fixed hardware/configuration,
warmup policy, throughput, latency distribution, and peak-memory measurements.
