# Data Contract

Timestamps, provenance, and quote sequence are correctness-critical. Invalid records fail fast; the
pipeline does not silently repair or forward-fill source data.

## Event input

Events use UTF-8 JSON Lines with exactly these fields:

| Field | Type | Meaning |
| --- | --- | --- |
| `schema_version` | string | Exact version, initially `1` |
| `event_id` | string | Stable identifier for the release and source revision |
| `event_type` | string | Initially `CPI` |
| `scheduled_at` | timestamp | Announced publication time |
| `released_at` | timestamp | Earliest verified public availability |
| `actual` | decimal string | First-release value, not a later revision |
| `consensus` | decimal string | Point-in-time pre-release consensus |
| `unit` | string | Shared unit for actual and consensus |
| `source` | string | Provider or public authority |
| `source_revision` | string | Immutable revision identifier |
| `retrieved_at` | timestamp | Time this artifact was retrieved |

Timestamps must contain a UTC offset and normalize to UTC internally. `scheduled_at <= released_at
<= retrieved_at`. Empty identifiers, non-finite decimals, unknown schemas, extra fields, and
duplicate event IDs are errors.

## Top-of-book quote input

Quotes use strict UTF-8 CSV. The legacy synthetic schema has the first seven fields below. The
receive-time schema adds `receive_timestamp`; no other optional or unknown fields are accepted.

| Field | Type | Meaning |
| --- | --- | --- |
| `instrument` | string | Raw contract identifier |
| `exchange_timestamp` | timestamp | Exchange event time with UTC offset |
| `receive_timestamp` | timestamp | Optional receipt time, not earlier than exchange time |
| `sequence` | non-negative integer | Source sequence within the instrument stream |
| `bid_ticks` | integer | Best bid expressed in the contract's integer ticks |
| `ask_ticks` | integer | Best ask expressed in integer ticks |
| `bid_size` | positive integer | Displayed best-bid quantity |
| `ask_size` | positive integer | Displayed best-ask quantity |

The input must be strictly increasing by `(exchange_timestamp, sequence)` within each instrument.
Bid may equal ask for a locked market but may not exceed ask. Duplicate sequence numbers within an
instrument are errors. Crossed or zero-size quotes are rejected rather than repaired.

Each file must contain one sequence-number domain per instrument. A provider whose sequence resets
by channel or session must preserve that domain in its adapter, partition the normalized files, or
produce a documented monotonic composite sequence; it may not silently discard the raw identifier.

The original alignment fixture omits receive timestamps. A real provider adapter must preserve both
clocks when receive timestamps exist. Absence of receive time is measured by the audit and becomes a
stated limitation of any latency analysis.

## Futures contract metadata

Contract metadata uses strict CSV with `product`, `instrument`, `listed_at`, `last_trade_at`,
nullable `first_notice_at`, positive decimal `tick_size`, and positive decimal
`contract_multiplier`. Instrument identifiers are unique. All lifecycle timestamps are UTC;
listing must precede last trade, and first notice must fall inside that lifecycle.

For each event, the selector considers only contracts listed by `released_at`. It removes contracts
inside configured last-trade or first-notice buffers, then chooses the earliest-expiring eligible
contract with an instrument-name tie-break. The resulting CSV and manifest preserve exact source
hashes. This calendar rule is causal and reproducible; replacing it with a liquidity rule requires
point-in-time volume observations, never future volume.

## Alignment contract

- The baseline is the last valid quote strictly before `released_at` and inside a configured freshness
  limit.
- For event-time horizon `h`, the sample is the last quote at or before `released_at + h`.
- A sample must not precede the baseline quote and must pass the same freshness limit relative to its
  target timestamp.
- No interpolation uses a future quote. Missing samples remain explicit.
- Midpoint is stored exactly as `mid_ticks_x2 = bid_ticks + ask_ticks`; dividing by two is deferred.
- Horizons are non-negative, unique, strictly increasing integer milliseconds.

## Aligned-path artifact

One canonical JSONL record represents one event/instrument path. It contains event provenance,
baseline quote state, requested horizons, as-of quote timestamps, bid/ask/size, exact doubled
midpoints, log returns, and the descriptive half-life when identifiable.

Aligned-path output schema 2 adds nullable `receive_timestamp` to every serialized quote state.

The Phase 1 reference half-life uses the final requested sample as its terminal state. The real
event-study phase must request the frozen 60-second horizon and replace a single terminal quote with
the chartered robust terminal estimator before confirmatory inference.

## Research-panel inputs

Phase 4 consumes two strict CSV panels. These are provider-neutral interchange boundaries, not a
substitute for documenting how a real adapter selected controls.

Event-return rows contain:

| Field | Meaning |
| --- | --- |
| `event_id` | Stable release identifier |
| `released_at` | Verified UTC release time |
| `actual`, `consensus`, `unit` | Point-in-time surprise inputs |
| `instrument` | Raw contract identifier selected before the event |
| `horizon_ms` | Cumulative event-time horizon |
| `log_return` | Cumulative midpoint log return from the pre-event baseline |

`(event_id, instrument, horizon_ms)` is unique, and event metadata must agree across every row for
one event.

Control-return rows contain `control_id`, `observed_at`, `instrument`, `horizon_ms`, and
`log_return`. Controls must be same-clock, non-event windows selected without reference to event
outcomes. `(control_id, instrument, horizon_ms)` is unique.

The development event file may contain only training and validation events. The final-test rows live
in a physically separate file and are accepted only by the explicitly acknowledged test command.

## Frozen prediction input

The execution simulator consumes strict CSV predictions with exactly these fields:

| Field | Meaning |
| --- | --- |
| `event_id` | Stable release identifier, unique in the prediction file |
| `released_at` | Verified UTC release time |
| `split` | `validation` or `test`; the current pipeline emits validation only |
| `instrument` | Raw executable contract identifier |
| `signal_available_at` | Earliest UTC time at which every feature and the prediction exist |
| `predicted_late_log_return` | Finite, frozen model output for the late window |

`signal_available_at` may not precede the release. Phase 6 constructs it from the frozen early
horizon plus an explicit assumed feature-receive delay. That assumption must be replaced by actual
point-in-time feature availability before a real economic claim.

## Event-scoped execution quote input

Execution quotes are strict CSV with `event_id` plus the receive-time top-of-book schema. Receive
time is mandatory. `(exchange_timestamp, sequence)` must increase within each event/instrument
stream, and sequences must be unique within that stream. Event scoping is an interchange
convenience for bounded windows, not permission to omit session-level gap audits in real data.

The simulator observes only the latest quote whose receive time is no later than
`signal_available_at`. Entry and exit use the first exchange quote at or after the modeled order
arrival time. This conservative BBO convention is deterministic but is not a queue-position or
market-impact model.

## Execution artifacts

- `validation_predictions.csv` is reloaded before simulation to enforce the prediction boundary.
- `execution_outcomes.jsonl` stores one trade or explicit no-trade result per prediction.
- `execution_report.json` stores configuration, aggregate costs/risk, and the sensitivity grid.
- `execution_manifest.json` hashes exact inputs and outputs and records
  `test_split_accessed=false`.
- `walk_forward_models.jsonl` stores the normal-return and lead-lag model fitted before each
  validation release plus exact training event identifiers.
- `walk_forward_predictions.csv`, outcomes, report, and manifest mirror the static artifacts while
  recording the expanding-window policy.

## Determinism and provenance

- Exact raw event and quote bytes are archived by SHA-256 before normalization.
- Existing content-addressed artifacts are verified before reuse.
- Canonical JSON uses sorted keys, compact stable separators, UTF-8, and one newline per record.
- Outputs are atomically replaced only after a complete successful build.
- The manifest records configuration, input/output hashes, counts, and rejection reasons.
- Wall-clock build time and current timestamps are excluded from deterministic artifacts.
