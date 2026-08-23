# Data-Source Feasibility Gate

No real-data study or economic claim may proceed until an event source and a market-data source pass
this audit on a representative pilot period.

Status: the normalized ingestion, contract-selection, audit, research, execution, and replay
boundaries are implemented. No licensed real source has been supplied, so this gate remains open.

## Event-source requirements

- Historical scheduled and actual publication timestamps with documented semantics.
- First-release actual CPI value and a revision policy.
- Point-in-time consensus captured before publication, including contributor-vintage semantics.
- Stable release identifiers and correction history.
- Permission to retain raw records, compute derived features, and publish non-infringing results.
- Coverage sufficient for chronological train, validation, and untouched test intervals.

## Market-data requirements

- Historical top-of-book quotes or better for the actual raw futures contracts.
- Timestamp resolution and clock meaning documented; receive timestamps strongly preferred.
- Sequence numbers or another reliable gap-detection mechanism.
- Bid, ask, sizes, trades if available, tick size, multiplier, fees, session, and expiration metadata.
- Documented handling of corrections, packet loss, crossed markets, and exchange halts.
- Rights to retain data locally and publish aggregate derived results.

## Pilot audits

1. Verify timestamps around daylight-saving transitions and release-time changes.
2. Measure missing and duplicated event records.
3. Measure quote gaps, stale states, locked/crossed markets, and timestamp ties per instrument.
4. Reconstruct contract choice using only pre-event information.
5. Identify simultaneous releases within the complete event window.
6. Compare exchange and receive-time ordering when both exist.
7. Estimate usable independent event count after all exclusions.
8. Hash and rebuild a sample twice to confirm byte-for-byte determinism.

## Stop conditions

The project remains synthetic-only if timestamp meaning, point-in-time consensus, contract mapping,
usage rights, or sequence integrity cannot be defended. Coarse bars may support a slower event study,
but they cannot support millisecond lead-lag or execution claims.
