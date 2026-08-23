# Milestones

## Phase 0 — charter and feasibility

- [x] Freeze the primary CPI lead-lag question and statistical unit.
- [x] Define descriptive horizons and the half-life interpretation.
- [x] Define event, quote, aligned-path, and manifest contracts.
- [x] Document leakage controls and the economic-analysis gate.
- [x] Define event-source and market-data feasibility audits.
- [ ] Select licensed real sources after a representative pilot.

## Phase 1 — small correct vertical slice

- [x] Add immutable domain objects and strict synthetic input parsing.
- [x] Implement backward-looking as-of quote alignment.
- [x] Calculate midpoint paths, log returns, and descriptive half-life.
- [x] Expose one reproducible CLI command.
- [x] Test timestamp boundaries, staleness, stream ordering, and known paths.

## Phase 2 — production-shaped artifacts

- [x] Archive exact raw bytes by SHA-256.
- [x] Write canonical aligned-path JSONL atomically.
- [x] Emit deterministic configuration, hashes, counts, and rejection audit.
- [x] Verify existing content-addressed artifacts before reuse.
- [x] Test idempotency and failure behavior.

## Phase 3 — real-data adapter and audit

- [ ] Integrate one event source and one quote source after approval of the feasibility pilot.
- [x] Preserve optional exchange and receive clocks in provider-neutral quote records.
- [x] Add strict contract metadata and point-in-time lifecycle-based roll selection.
- [x] Produce coverage, co-event, sequence-gap, staleness, and latency audits.
- [x] Implement frozen train, validation, and final-test intervals with horizon purging.

## Phase 4 — reference event study

- [x] Define strict event-return and same-clock control-return panels.
- [x] Fit per-instrument/horizon control medians before the training cutoff.
- [x] Calculate cumulative abnormal log returns.
- [x] Estimate event-level bootstrap intervals and sign-flip p-values.
- [x] Apply false-discovery-rate adjustment to exploratory grouped tests.
- [ ] Replace the synthetic panels with audited real aligned/control windows.

## Phase 5 — prespecified lead-lag baseline

- [x] Construct one independent row per release for the frozen 250 ms--5 s regression.
- [x] Fit surprise normalization and OLS coefficients on training events only.
- [x] Report event-level HC1 robust errors, p-values, and condition diagnostics.
- [x] Evaluate validation against the frozen training-mean baseline.
- [x] Serialize a deterministic frozen model bundle.
- [x] Keep the final-test file behind a separate acknowledged command.
- [ ] Execute and interpret the primary test on audited real data.

## Phase 6 — reference economic simulation

- [x] Materialize frozen validation predictions behind a strict CSV boundary.
- [x] Stamp every prediction with an explicit causal signal-availability time.
- [x] Reject substituted event panels using the development-data hash frozen in the model.
- [x] Observe quotes by receive time and fill only after computation and routing latency.
- [x] Cross bid/ask and decompose midpoint P&L, spread, slippage, depth penalty, and fees.
- [x] Cap contracts by displayed participation and gross notional.
- [x] Reject overlapping positions and stop new trades after a cumulative loss limit.
- [x] Report no-trade reasons, drawdown, break-even slippage, and a latency/cost grid.
- [x] Keep the final-test split inaccessible to the validation simulator.
- [ ] Replace sparse synthetic BBO states with audited real quote or depth replay.
- [x] Run expanding-window refitting before every validation release.
- [ ] Run one untouched economic test on audited real data.

## Phase 7 — profile-guided C++20 replay

- [x] Add a deterministic Python alignment benchmark with separate build and query timings.
- [x] Profile before changing the reference implementation.
- [x] Measure and reject an already-sorted fast path after it regressed index construction.
- [x] Implement a C++20 structure-of-arrays replay/alignment kernel.
- [x] Verify exact reference parity for baselines, samples, sequences, midpoints, and half-life.
- [x] Compare identical workload checksums and report local median throughput/latency.
- [ ] Measure peak memory and tail latency on representative multi-instrument real sessions.
- [ ] Evaluate a monotonic-cursor replay only after real event-day partitions exist.

## Phase 8 — optional ML gate

- [x] Evaluate the gate and record a no-go decision for the current synthetic sample.
- [x] Avoid adding PyTorch while effective independent sample size is six validation releases.
- [ ] Re-evaluate only after real-data coverage, classical baselines, and nested temporal evaluation
  satisfy `ML_GATE.md`.

## Phase 9 — portfolio and reproducibility release

- [x] Provide one-command verification, portfolio demo, and matched benchmark workflows.
- [x] Add Python 3.11/3.12 CI with C++20 build, tests, and parity checking.
- [x] Publish architecture, data, execution, performance, and ML-gate documentation.
- [x] Add a real-data integration runbook and explicit external stop conditions.
- [x] Add an interview narrative and measurable, qualified résumé bullets.
- [x] Record the local reference implementation as complete without claiming empirical alpha.
