# Real-Data Integration Runbook

## 1. Approve sources before coding adapters

Record timestamp semantics, revision/vintage policy, symbology, sequence domain, retention rights,
and publication rights. Stop if verified release time, point-in-time consensus, raw-contract mapping,
or quote ordering cannot be defended.

## 2. Normalize without repairing silently

Produce the exact event, receive-time quote, contract metadata, event-return, control-return, and
execution-quote schemas in `DATA_CONTRACT.md`. Preserve raw identifiers and bytes. Invalid rows must
fail or enter an explicit rejection artifact; they must not be silently forward-filled.

## 3. Run the pre-research gates

1. Build point-in-time contract selections and inspect roll-buffer decisions.
2. Run the coverage/sequence/latency/co-event audit on a representative pilot.
3. Verify daylight-saving and historical release-time changes manually.
4. Freeze chronological train, validation, and final-test intervals.
5. Store final-test event returns in a physically separate path.

## 4. Fit development research

Run the development pipeline only on training/validation inputs. Review event counts, exclusions,
normal-return cells, condition number, robust standard errors, grouped uncertainty, and validation
error against the training-mean baseline. Freeze decisions before test access.

## 5. Evaluate economic assumptions

Calibrate fees, market-data delay, computation delay, routing delay, liquidity participation, and
slippage from defensible sources. Run expanding-window validation. Treat sparse or missing execution
states as no-trades. Reject the strategy if cost or latency sensitivity eliminates the edge.

## 6. Open the final test once

Use the acknowledged final-test command only after code, exclusions, model, thresholds, and costs
are frozen. Never overwrite its report. Report null or negative results as first-class outcomes.

## 7. Rebenchmark representative replay

Repeat parity, throughput, tail-latency, and peak-memory measurements on full event-day partitions.
Only then evaluate monotonic cursors, day-level parallelism, allocator changes, SIMD, or further C++
optimization.
