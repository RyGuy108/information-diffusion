# Project Status

## Reference implementation: complete

The repository is complete as a reproducible synthetic/reference engineering project. It includes
strict timestamped inputs, content-addressed provenance, quality audits, point-in-time contract
selection, event studies, robust lead-lag inference, static and expanding-window validation,
quote-based costed execution, risk controls, a parity-checked C++20 replay kernel, tests, CI,
benchmarks, and interview documentation.

Completion means the software makes its assumptions testable and fails safely. It does not mean a
trading strategy has been validated.

## External empirical extension: blocked on data

The following require licensed, representative inputs that are not present in the workspace:

- verified point-in-time CPI consensus history and first-release semantics;
- receive-time futures quotes or depth with sequence integrity and usage rights;
- session, fee, expiration, and contract-roll metadata for the studied period;
- enough independent releases for chronological development and one untouched test.

Until those pass the feasibility audit, all statistical, P&L, and latency outputs remain synthetic
software evidence. The code intentionally refuses to turn that absence into a market claim.

## Reproduction contract

```bash
make verify
make portfolio-demo
make benchmark-report
make package
```

`make verify` runs Python lint/tests, C++ tests, and Python/C++ parity. `make portfolio-demo` rebuilds
all deterministic synthetic artifacts without opening the isolated final-test panel. The final-test
command remains a separate acknowledged action and is not part of routine verification. `make
package` builds a source distribution containing the Python, C++20, tests, fixtures, benchmarks, and
documentation plus a Python wheel for the command-line package.

The verified release snapshot and deterministic manifest hashes are recorded in
[`RELEASE_EVIDENCE.md`](RELEASE_EVIDENCE.md).
