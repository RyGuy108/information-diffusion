# Information Diffusion Lab

A market microstructure experiment on scheduled CPI releases. It asks whether the first move in Treasury futures adds information about the next move in E-mini S&P 500 futures. The checked-in workflow uses synthetic market data.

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
