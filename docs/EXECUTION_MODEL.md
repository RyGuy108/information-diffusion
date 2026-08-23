# Execution Model

## Purpose and scope

The reference simulator answers a narrow engineering question: given an already serialized prediction,
what would a deterministic marketable round trip look like after explicit observation, computation,
and routing delays? It does not train a model, infer queue position, or claim that the synthetic
strategy is tradable.

## Event timeline

1. The early feature window ends at `released_at + 250 ms` in the frozen lead-lag specification.
2. `signal_available_at` adds an explicit feature-receive delay.
3. The decision observes only quotes received by that time and rejects stale state.
4. Entry arrival adds computation latency and order-routing latency.
5. Exit arrival is the frozen 5-second horizon plus order-routing latency.
6. Each fill uses the first BBO state with exchange time at or after arrival.

Using the next BBO state avoids midpoint fills and does not backdate an order into a state that
existed before arrival. It can still be optimistic because top-of-book data cannot establish queue
priority, hidden liquidity, sweep impact, or whether displayed size was actually available to this
order.

## Decision and sizing

The absolute predicted log return is converted to an approximate price change in integer ticks with
`abs(expm1(prediction)) * observed_mid_ticks`. A trade is rejected unless this exceeds:

```text
observed spread
+ two configured slippage sides
+ round-trip fees expressed in ticks
+ optional edge buffer
```

Direction is the sign of the prediction. Quantity is the minimum of the configured contract limit,
the chosen-side displayed size times the participation cap, and the gross-notional limit. All of
those inputs are available at the decision time.

## P&L ledger

```text
gross midpoint P&L
- entry and exit half-spread cost
- configured per-side slippage
- depth penalty when realized fill-side capacity is below chosen quantity
- exchange/clearing/brokerage fee input
= net P&L
```

The ledger prevents double-counting the spread. It reports total contracts, entry notional, net
return on summed entry notional, win rate, maximum drawdown, and additional per-side slippage that
would reduce aggregate net P&L to zero.

## Portfolio and risk rules

- At most one position may be active; an overlapping release receives an explicit no-trade result.
- No new trades are admitted after cumulative realized P&L reaches the configured loss limit.
- Missing, stale, late, or non-positive holding-period quotes produce explicit reasons.
- Latency and slippage sensitivity reruns the same frozen predictions without refitting.

## Known limitations and next gate

The synthetic fixture has three BBO states per event and six validation events. It exists to test
causal timestamp behavior and cost accounting. Real evaluation requires continuous audited replay,
contract/session metadata, gap policy, empirically calibrated fees and slippage, full depth or a
clearly bounded top-of-book model, and an untouched final economic test. Expanding-window validation
refitting is implemented, but synthetic folds do not establish statistical or economic validity.
