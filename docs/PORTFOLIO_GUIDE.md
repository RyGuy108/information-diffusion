# Portfolio and Interview Guide

## Thirty-second explanation

This project measures how scheduled CPI information propagates from Treasury futures into equity
index futures. The engineering focus is point-in-time correctness: immutable raw inputs, dual clocks,
causal contract selection, event-level inference, expanding-window refits, executable quote fills,
and a C++ replay kernel that must match the Python reference before it can be benchmarked.

## Technical discussion path

1. Start with the leakage boundary: release events are the independent unit, folds are chronological,
   current prediction features contain no late target, and final-test data is physically separate.
2. Explain price representation and lookup: integer ticks and nanoseconds avoid floating timestamp
   ambiguity; strict baseline uses `< release`, horizon samples use `<= target`, and missingness stays
   explicit.
3. Explain inference: control medians are fitted before the cutoff, OLS uses HC1 errors, and
   exploratory grouped tests receive false-discovery-rate adjustment.
4. Explain execution: receive time determines observation, order arrival determines fill eligibility,
   and midpoint P&L is decomposed into spread, slippage/depth, and fees.
5. Explain optimization: profiling identified grouping/sorting; an attempted Python fast path
   regressed and was reverted; a parity-checked C++20 structure-of-arrays kernel delivered the
   measured local speedup.
6. End with limitations: BBO is not queue simulation, synthetic events are not independent market
   evidence, and real claims are blocked on audited licensed data.

## Defensible résumé bullets

- Built a deterministic Python market-microstructure research system with strict UTC/receive-time
  contracts, SHA-256 provenance, purged chronological splits, robust event-level inference,
  expanding-window validation, and quote-based transaction-cost simulation.
- Implemented a C++20 structure-of-arrays event-replay kernel and exact Python parity harness;
  measured approximately 30x higher alignment throughput and 9.9x faster index construction on a
  matched 200,000-quote/1,000-event local synthetic benchmark.
- Designed causal futures contract selection, explicit latency/liquidity/risk controls, deterministic
  sensitivity reports, and an isolated acknowledged final-test gate backed by automated tests and CI.

These bullets describe measured engineering behavior only. Do not add claims of alpha, live trading,
production HFT latency, real exchange data, or GPU acceleration.

## Likely interview questions

- Why is exchange time insufficient for a tradable signal?
- Why is the release event, not the quote update, the independent sample?
- Where can contract-roll leakage enter, and how does the selector prevent it?
- Why use HC1 errors, and what dependence remains unmodeled?
- How can a next-BBO fill still be optimistic?
- Why was structure-of-arrays chosen, and what did the benchmark exclude?
- What evidence would be required before adding PyTorch, CUDA, or a monotonic replay cursor?
