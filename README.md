# Information Diffusion Lab

A market microstructure experiment on scheduled CPI releases. It asks whether the first move in Treasury futures adds information about the next move in E-mini S&P 500 futures. The checked-in workflow uses synthetic market data.

## See it run

All numbers below come from the checked-in synthetic fixtures (instruments ending in `_SYNTH`), not real market data.

![Terminal output of the tests, the C++20 build, the parity check and the replay benchmark](docs/images/verify-and-benchmark.png)

1. **Tests:** the Python suite passes.
2. **C++20 build:** the replay kernel compiles with `-O3` alongside its own test binary.
3. **Parity:** the C++ replay output matches the Python reference on the fixture events.
4. **Benchmark:** on 200,000 quotes and 1,000 events, the C++ kernel's median alignment time is about 32x faster than Python on this machine.
5. **Same work:** both implementations produce the same checksum over the same workload.

![Terminal output of make portfolio-demo and the reports it writes](docs/images/portfolio-demo.png)

1. **Alignment:** quotes for three instruments are aligned to the CPI release with no rejected paths.
2. **Research fit:** the lead-lag model is fit on 18 development events, with the test split left untouched.
3. **Validation:** on 6 held-out events the model's RMSE is well below the baseline's.
4. **Walk-forward:** the model is refit on an expanding window before each validation release.
5. **Execution costs:** gross midpoint P&L of $575 becomes $362.50 after spread, slippage and fees.

![Chart of aligned return paths and a latency/slippage P&L grid](docs/images/paths-and-sensitivity.png)

1. **Rates move first:** the synthetic 2-year Treasury path (`ZT_SYNTH`) has a 250 ms half-life and the largest move.
2. **Equities lag:** the synthetic E-mini path (`ES_SYNTH`) has a 1000 ms half-life, which is the delay the lead-lag model tries to use.
3. **Low latency:** at 100 or 500 microseconds of order latency the strategy trades, and net P&L falls as slippage rises.
4. **High latency:** at 1000 microseconds or more no trades are placed; the report gives `non_positive_holding_period` as the reason.

Reproduce with `make verify`, `make benchmark-report` and `make portfolio-demo`. The project writes no figures itself; the chart was plotted with matplotlib from `outputs/fixture/aligned_paths.jsonl` and `outputs/research-fixture/execution/execution_report.json`. Benchmark timings vary by machine.

## How it works

Python aligns quotes to the release timestamp, builds event return paths, and runs control-adjusted event studies and lead–lag models. An expanding-window evaluation uses only data available before each prediction. A separate execution simulator models delayed fills and trading costs. A C++20 replay kernel is tested against the Python reference before the benchmark compares their performance.

## Run locally

Use Python 3.11+, Make, and a C++20 compiler.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
make verify
make portfolio-demo
```

The demo writes aligned paths, validation predictions, and execution reports under `outputs/`. The simulated P&L illustrates the execution code. Run `make benchmark-report` for the replay comparison. See the [research method](docs/RESEARCH_METHOD.md), [execution model](docs/EXECUTION_MODEL.md), and [input data contract](docs/DATA_CONTRACT.md).
