from datetime import UTC, datetime, timedelta

import pytest

from information_diffusion.domain import Quote
from information_diffusion.execution import (
    ExecutionConfig,
    InstrumentExecutionSpec,
    NoTrade,
    SimulatedTrade,
    run_sensitivity_grid,
    simulate_backtest,
    summarize_backtest,
)
from information_diffusion.execution_data import ExecutionQuote, FrozenPrediction

RELEASED_AT = datetime(2025, 1, 15, 14, 30, tzinfo=UTC)


def prediction(
    value: float,
    *,
    event_id: str = "event-1",
    released_at: datetime = RELEASED_AT,
) -> FrozenPrediction:
    return FrozenPrediction(
        event_id=event_id,
        released_at=released_at,
        split="validation",
        instrument="ES",
        signal_available_at=released_at + timedelta(milliseconds=250),
        predicted_late_log_return=value,
    )


def execution_quote(
    sequence: int,
    milliseconds: int,
    bid: int,
    ask: int,
    *,
    size: int = 10,
    receive_delay_us: int = 100,
    event_id: str = "event-1",
    released_at: datetime = RELEASED_AT,
) -> ExecutionQuote:
    exchange_timestamp = released_at + timedelta(milliseconds=milliseconds)
    return ExecutionQuote(
        event_id=event_id,
        quote=Quote(
            instrument="ES",
            exchange_timestamp=exchange_timestamp,
            receive_timestamp=exchange_timestamp + timedelta(microseconds=receive_delay_us),
            sequence=sequence,
            bid_ticks=bid,
            ask_ticks=ask,
            bid_size=size,
            ask_size=size,
        ),
    )


def spec() -> InstrumentExecutionSpec:
    return InstrumentExecutionSpec(
        instrument="ES",
        tick_size=1.0,
        contract_multiplier=1.0,
        fee_per_contract_per_side=1.0,
    )


def config(**changes: object) -> ExecutionConfig:
    values = {
        "computation_latency_us": 0,
        "order_latency_us": 0,
        "observed_quote_max_age_us": 100_000,
        "max_contracts": 1,
        "max_displayed_participation": 0.1,
        "max_gross_notional": 1_000.0,
        "maximum_cumulative_loss": 1_000.0,
        "slippage_ticks_per_side": 1.0,
        "depth_penalty_ticks": 2.0,
        "edge_buffer_ticks": 0.0,
    }
    values.update(changes)
    return ExecutionConfig(**values)  # type: ignore[arg-type]


def quotes_for_long_move() -> tuple[ExecutionQuote, ...]:
    return (
        execution_quote(1, 200, 99, 101),
        execution_quote(2, 300, 100, 102),
        execution_quote(3, 1001, 110, 112),
    )


def test_long_trade_uses_spread_slippage_and_fees() -> None:
    outcomes = simulate_backtest(
        [prediction(0.10)],
        quotes_for_long_move(),
        spec(),
        config(),
        exit_horizon_ms=1000,
    )

    trade = outcomes[0]
    assert isinstance(trade, SimulatedTrade)
    assert trade.gross_midpoint_pnl == 10.0
    assert trade.spread_cost == 2.0
    assert trade.slippage_cost == 2.0
    assert trade.fee_cost == 2.0
    assert trade.net_pnl == 4.0
    summary = summarize_backtest(outcomes)
    assert summary["net_pnl"] == 4.0
    assert summary["break_even_additional_slippage_ticks_per_side"] == 2.0


def test_short_trade_uses_bid_then_ask_cost_decomposition() -> None:
    quotes = (
        execution_quote(1, 200, 99, 101),
        execution_quote(2, 300, 100, 102),
        execution_quote(3, 1001, 90, 92),
    )

    outcome = simulate_backtest(
        [prediction(-0.10)], quotes, spec(), config(), exit_horizon_ms=1000
    )[0]

    assert isinstance(outcome, SimulatedTrade)
    assert outcome.direction == "short"
    assert outcome.net_pnl == 4.0


def test_prediction_below_observable_cost_does_not_trade() -> None:
    outcome = simulate_backtest(
        [prediction(0.001)],
        quotes_for_long_move(),
        spec(),
        config(),
        exit_horizon_ms=1000,
    )[0]

    assert isinstance(outcome, NoTrade)
    assert outcome.reason == "predicted_edge_below_cost"


def test_latency_sensitivity_can_change_the_entry_quote() -> None:
    quotes = (
        execution_quote(1, 200, 99, 101),
        execution_quote(2, 251, 100, 102),
        execution_quote(3, 252, 104, 106),
        execution_quote(4, 1001, 110, 112),
    )

    reports = run_sensitivity_grid(
        [prediction(0.10)],
        quotes,
        spec(),
        config(slippage_ticks_per_side=0.0),
        exit_horizon_ms=1000,
        order_latencies_us=(0, 1500),
        slippage_ticks_per_side=(0.0,),
    )

    assert reports[0]["metrics"]["net_pnl"] > reports[1]["metrics"]["net_pnl"]


def test_stale_observable_quote_is_rejected() -> None:
    stale = execution_quote(1, 0, 99, 101, receive_delay_us=0)

    outcome = simulate_backtest(
        [prediction(0.10)],
        [stale],
        spec(),
        config(observed_quote_max_age_us=1000),
        exit_horizon_ms=1000,
    )[0]

    assert isinstance(outcome, NoTrade)
    assert outcome.reason == "stale_observable_quote"


def test_execution_config_rejects_unbounded_participation() -> None:
    with pytest.raises(ValueError, match="participation"):
        config(max_displayed_participation=1.1)


def test_overlapping_positions_are_rejected() -> None:
    second_release = RELEASED_AT + timedelta(milliseconds=500)
    quotes = quotes_for_long_move() + (
        execution_quote(1, 200, 99, 101, event_id="event-2", released_at=second_release),
        execution_quote(2, 300, 100, 102, event_id="event-2", released_at=second_release),
        execution_quote(3, 1001, 110, 112, event_id="event-2", released_at=second_release),
    )

    outcomes = simulate_backtest(
        [prediction(0.10), prediction(0.10, event_id="event-2", released_at=second_release)],
        quotes,
        spec(),
        config(),
        exit_horizon_ms=1000,
    )

    assert isinstance(outcomes[0], SimulatedTrade)
    assert isinstance(outcomes[1], NoTrade)
    assert outcomes[1].reason == "overlapping_position"


def test_cumulative_loss_limit_stops_later_events() -> None:
    second_release = RELEASED_AT + timedelta(seconds=2)
    losing_quotes = (
        execution_quote(1, 200, 99, 101),
        execution_quote(2, 300, 100, 102),
        execution_quote(3, 1001, 80, 82),
        execution_quote(1, 200, 99, 101, event_id="event-2", released_at=second_release),
        execution_quote(2, 300, 100, 102, event_id="event-2", released_at=second_release),
        execution_quote(3, 1001, 110, 112, event_id="event-2", released_at=second_release),
    )

    outcomes = simulate_backtest(
        [prediction(0.10), prediction(0.10, event_id="event-2", released_at=second_release)],
        losing_quotes,
        spec(),
        config(maximum_cumulative_loss=1.0),
        exit_horizon_ms=1000,
    )

    assert isinstance(outcomes[0], SimulatedTrade)
    assert outcomes[0].net_pnl < -1.0
    assert isinstance(outcomes[1], NoTrade)
    assert outcomes[1].reason == "cumulative_loss_limit_reached"
