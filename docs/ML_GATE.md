# ML Model Gate

## Current decision: no-go

Do not add PyTorch or a sequence model to the current project state. The development fixture has 18
synthetic releases and only six validation releases. Quote updates within one release are correlated
observations, not additional independent samples. A neural model would add parameters and systems
surface without defensible statistical evidence.

## Conditions for reconsideration

All of the following must be true before Phase 8 begins:

1. Audited real event, receive-time market data, contract mapping, and control windows pass the
   feasibility gate.
2. Effective independent release counts support chronological training, model selection, nested
   validation, and one untouched test after exclusions; a learning curve or power analysis must
   justify the model size.
3. The median normal-return model and frozen OLS lead-lag model have reproducible walk-forward
   baselines including calibration and economic metrics after costs.
4. The proposed sequence representation uses only states observable by its prediction timestamp and
   masks missing/gapped data explicitly.
5. Hyperparameters and early stopping are selected without final-test feedback.
6. Incremental validation benefit is stable across time folds and materially exceeds uncertainty,
   cost, latency, and maintenance penalties.

## Smallest acceptable experiment

If the gate later passes, start with a compact causal encoder over a fixed pre-decision BBO window,
not a large price-prediction network. Compare it with the same frozen linear and naive baselines,
ablate each feature group, calibrate outputs, and measure CPU inference latency before considering
GPU/CUDA work. PyTorch belongs only after this experiment has enough independent events to fail
honestly.
