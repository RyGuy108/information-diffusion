# Project Charter

## Objective

Build a point-in-time research system that measures how a scheduled CPI release propagates from
Treasury futures to equity-index futures, then determine whether any delayed adjustment remains
after realistic observation, execution, and transaction costs.

The project succeeds if it produces a reproducible and statistically defensible null result. It is
not required to discover a profitable strategy.

## Frozen primary research question

For scheduled U.S. CPI releases at their verified publication timestamp, does the 0--250 ms return
in 2-year Treasury futures contain incremental information about the 250 ms--5 s return in E-mini
S&P 500 futures after controlling for ES's own 0--250 ms return and the point-in-time CPI surprise?

The intended primary regression is:

```text
late_es_return = alpha
               + beta_rate * early_two_year_return
               + beta_es * early_es_return
               + beta_surprise * standardized_cpi_surprise
               + error
```

The primary null is `beta_rate = 0`. This is a predictive lead-lag test, not proof of economic
causality.

## Frozen descriptive estimands

- Midpoint log return at 10, 50, 100, 250, and 500 ms and 1, 2, 5, 10, 30, and 60 s.
- Abnormal return relative to a same-instrument, same-clock non-event control model.
- Spread and displayed-size response around the release.
- Information half-life relative to a robust 60-second terminal midpoint.
- Paired differences in reaction speed across 2-year Treasury, 10-year Treasury, and ES futures.

Half-life is a retrospective descriptive measurement. A future terminal price used to calculate it
may not appear in a trading feature.

## Information set

An event is usable only when its release timestamp and revision semantics are documented. Consensus
must be a point-in-time value published before the release. A quote is observable according to its
receive timestamp when one exists. Exchange timestamp alone does not establish when an external
strategy could react.

The initial implementation contains synthetic events and quotes. Real analysis is blocked until a
data-source audit passes every gate in `DATA_SOURCE_FEASIBILITY.md`.

## Initial universe

- Event type: U.S. CPI release, treated separately from other macro announcements.
- Candidate instruments: raw 2-year Treasury, 10-year Treasury, and E-mini S&P 500 futures
  contracts.
- Primary early window: `[0 ms, 250 ms]` after verified release.
- Primary late window: `(250 ms, 5 s]`.
- Terminal descriptive horizon: 60 seconds.
- Unit of statistical independence and dataset splitting: the release event, not a quote or bin.

Instrument symbols are deliberately not frozen until a licensed source's symbology and roll rules
are audited.

## Leakage and bias controls

- Split events chronologically; all instruments and bins for one release remain in one fold.
- Fit normal-return models, scalers, surprise normalization, thresholds, and strategy parameters on
  training events only.
- Freeze the final test interval before it is read by modeling code.
- Use only consensus vintages timestamped before the release.
- Select a futures contract using a rule computable before the event; never use future volume to
  choose the contract.
- Exclude or explicitly model simultaneous scheduled releases rather than silently attributing the
  entire move to CPI.
- Correct exploratory asset/lag/horizon scans for multiple testing. The frozen primary test is
  reported separately.
- Count events, not quote updates, when describing effective sample size.

## Economic-analysis gate

A later backtest must:

1. Produce signals from data observable by the decision timestamp.
2. Add market-data, computation, and order-routing latency.
3. Fill buys at or above an available ask and sells at or below an available bid.
4. Reject stale, crossed, invalid, or sequence-gapped market state.
5. Include exchange, clearing, and brokerage fees without double-counting the spread.
6. Limit size relative to displayed liquidity and test additional slippage.
7. Use chronological walk-forward fitting and an untouched final test period.
8. Report break-even cost and latency sensitivity, including a no-trade conclusion when warranted.

## Employer-facing evidence

When complete, the project should demonstrate timestamp correctness, market-data engineering,
event-study design, clustered inference, realistic execution simulation, deterministic builds,
profiling, and evidence-based C++20 optimization. It should not claim production HFT performance
without receive timestamps, full depth, queue modeling, and representative infrastructure.

