# Research Method

## Normal and abnormal returns

For each instrument `i` and horizon `h`, the reference normal-return model is the median same-clock
return across audited non-event controls strictly before the training cutoff:

```text
expected_return[i, h] = median(control_return[c, i, h])
abnormal_return[e, i, h] = event_return[e, i, h] - expected_return[i, h]
```

The median model is intentionally simple. A time-of-day or volatility-conditioned alternative must
beat it on validation data before replacing it. Control selection itself belongs to the real-data
adapter and must exclude macro-event overlap without using event outcomes.

## Event-study inference

Estimates are grouped by chronological split, instrument, and horizon. Standard errors and bootstrap
confidence intervals operate on release events. Quote updates are never treated as independent
replicates. A two-sided sign-flip test provides a reference null under symmetric event effects.

The prespecified primary lead-lag test is reported independently. Exploratory split/instrument/
horizon event-study tests receive Benjamini-Hochberg false-discovery-rate adjustment.

## Primary lead-lag row

For each CPI release:

```text
early_rate = abnormal_return[rate_future, 250 ms]
early_es   = abnormal_return[ES, 250 ms]
late_es    = abnormal_return[ES, 5 s] - abnormal_return[ES, 250 ms]
surprise_z = training-standardized(actual - consensus)
```

The training regression is:

```text
late_es = alpha + beta_rate * early_rate
                + beta_es * early_es
                + beta_surprise * surprise_z
                + error
```

OLS coefficients are accompanied by HC1 heteroskedasticity-robust standard errors and asymptotic
normal p-values. The design must be full rank and below a frozen condition-number threshold.

## Evaluation policy

- Training fits the control medians, surprise normalization, and regression.
- Validation reports RMSE, MAE, mean error, direction accuracy, and out-of-sample R-squared against
  the frozen training-target mean.
- Final-test events are stored in a separate file.
- The development command rejects test-period rows.
- The frozen bundle embeds hashes of both development inputs.
- The test command requires explicit acknowledgement, never refits the model, and refuses to
  overwrite an existing final-test report.

Synthetic results validate software behavior only. They provide no evidence about actual market
diffusion, statistical significance, or tradability.

## Economic validation policy

The Phase 6 reference converts only frozen validation predictions into hypothetical orders. The
decision threshold compares predicted price change with the observed spread, configured slippage,
round-trip fees, and an optional edge buffer. Quantity uses only displayed size visible at the
decision time, a participation cap, a contract cap, and a gross-notional cap.

Reported midpoint P&L is an accounting baseline. Net P&L subtracts the separately calculated spread,
per-side slippage/depth penalty, and fees. Results must include no-trade reasons, maximum drawdown,
break-even additional slippage, and a cost/latency grid. The synthetic fixture intentionally makes
some high-latency cells unfillable because its quote stream is sparse; those cells test failure
handling rather than estimate real fill probability.

The reference workflow now performs expanding-window refits before each validation release. Normal
returns use controls observed before the fold cutoff; the regression uses only earlier releases;
and current prediction features omit the late target by construction. A real economic test still
requires audited contract mapping, representative quote/depth windows, calibrated costs, and a
physically untouched final period.
