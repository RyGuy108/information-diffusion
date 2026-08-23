.PHONY: check test lint fixture contract-fixture research-fixture execution-fixture cpp-check \
	cpp-parity benchmark-python benchmark-cpp benchmark-report verify portfolio-demo package

check: lint test

verify: check cpp-parity

portfolio-demo: fixture contract-fixture execution-fixture

package:
	python -m build

test:
	python -m pytest

lint:
	python -m ruff check .

fixture:
	python -m information_diffusion.cli build \
		--events tests/fixtures/events.jsonl \
		--quotes tests/fixtures/quotes.csv \
		--output-dir outputs/fixture \
		--instruments ZT_SYNTH ZN_SYNTH ES_SYNTH \
		--horizons-ms 0 100 250 500 1000 5000 \
		--freshness-ms 1000 \
		--half-life-sustain-samples 2

contract-fixture:
	python -m information_diffusion.cli select-contracts \
		--events tests/fixtures/events.jsonl \
		--contracts tests/fixtures/contracts.csv \
		--output-dir outputs/contract-fixture \
		--product ES

research-fixture:
	python -m information_diffusion.cli generate-research-fixture \
		--output-dir outputs/research-fixture/inputs
	python -m information_diffusion.cli fit-research \
		--event-returns outputs/research-fixture/inputs/development_event_returns.csv \
		--control-returns outputs/research-fixture/inputs/control_returns.csv \
		--output-dir outputs/research-fixture/development \
		--train-end 2021-01-01T00:00:00Z \
		--validation-end 2021-07-01T00:00:00Z \
		--test-end 2021-11-01T00:00:00Z \
		--rate-instrument ZT_SYNTH \
		--target-instrument ES_SYNTH \
		--bootstrap-repetitions 200 \
		--random-seed 17

execution-fixture: research-fixture
	python -m information_diffusion.cli generate-execution-fixture \
		--event-returns outputs/research-fixture/inputs/development_event_returns.csv \
		--output outputs/research-fixture/inputs/execution_quotes.csv
	python -m information_diffusion.cli simulate-validation \
		--event-returns outputs/research-fixture/inputs/development_event_returns.csv \
		--frozen-model outputs/research-fixture/development/frozen_model.json \
		--execution-quotes outputs/research-fixture/inputs/execution_quotes.csv \
		--output-dir outputs/research-fixture/execution \
		--instrument ES_SYNTH \
		--tick-size 0.25 \
		--contract-multiplier 50 \
		--fee-per-contract-per-side 1.25 \
		--feature-receive-latency-us 1000 \
		--computation-latency-us 100 \
		--order-latency-us 500 \
		--observed-quote-max-age-us 2000 \
		--max-contracts 2 \
		--max-displayed-participation 0.1 \
		--max-gross-notional 500000 \
		--maximum-cumulative-loss 1000 \
		--slippage-ticks-per-side 0.25 \
		--depth-penalty-ticks 2 \
		--sensitivity-order-latencies-us 100 500 1000 2000 \
		--sensitivity-slippage-ticks 0 0.25 0.5 1
	python -m information_diffusion.cli simulate-walk-forward-validation \
		--event-returns outputs/research-fixture/inputs/development_event_returns.csv \
		--control-returns outputs/research-fixture/inputs/control_returns.csv \
		--frozen-model outputs/research-fixture/development/frozen_model.json \
		--execution-quotes outputs/research-fixture/inputs/execution_quotes.csv \
		--output-dir outputs/research-fixture/walk-forward \
		--instrument ES_SYNTH \
		--tick-size 0.25 \
		--contract-multiplier 50 \
		--fee-per-contract-per-side 1.25 \
		--feature-receive-latency-us 1000 \
		--computation-latency-us 100 \
		--order-latency-us 500 \
		--observed-quote-max-age-us 2000 \
		--max-contracts 2 \
		--max-displayed-participation 0.1 \
		--max-gross-notional 500000 \
		--maximum-cumulative-loss 1000 \
		--slippage-ticks-per-side 0.25 \
		--depth-penalty-ticks 2 \
		--sensitivity-order-latencies-us 100 500 1000 2000 \
		--sensitivity-slippage-ticks 0 0.25 0.5 1

cpp-check:
	$(MAKE) -C cpp check

cpp-parity: cpp-check
	PYTHONPATH=src python benchmarks/verify_cpp_parity.py --binary cpp/build/replay_cli

benchmark-python:
	PYTHONPATH=src python benchmarks/benchmark_alignment.py \
		--quote-count 200000 --event-count 1000 --repetitions 21

benchmark-cpp: cpp-check
	cpp/build/replay_cli benchmark 200000 1000 21 0,100,250,500,1000,5000

benchmark-report: cpp-check
	PYTHONPATH=src python -m benchmarks.compare_alignment \
		--binary cpp/build/replay_cli \
		--quote-count 200000 --event-count 1000 --repetitions 21 \
		--output outputs/benchmark_report.json
