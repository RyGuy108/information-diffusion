"""Quote-based, latency-aware reference execution simulation."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from math import expm1, floor, isfinite
from typing import Any, Literal

from information_diffusion.domain import Quote, format_timestamp
from information_diffusion.execution_data import ExecutionQuote, FrozenPrediction

Direction = Literal["long", "short"]


@dataclass(frozen=True, slots=True)
class InstrumentExecutionSpec:
    instrument: str
    tick_size: float
    contract_multiplier: float
    fee_per_contract_per_side: float

    def __post_init__(self) -> None:
        if not self.instrument:
            raise ValueError("instrument must be non-empty")
        for field in ("tick_size", "contract_multiplier"):
            value = getattr(self, field)
            if not isfinite(value) or value <= 0.0:
                raise ValueError(f"{field} must be finite and positive")
        if (
            not isfinite(self.fee_per_contract_per_side)
            or self.fee_per_contract_per_side < 0.0
        ):
            raise ValueError("fee_per_contract_per_side must be finite and non-negative")

    @property
    def tick_value(self) -> float:
        return self.tick_size * self.contract_multiplier


@dataclass(frozen=True, slots=True)
class ExecutionConfig:
    computation_latency_us: int
    order_latency_us: int
    observed_quote_max_age_us: int
    max_contracts: int
    max_displayed_participation: float
    max_gross_notional: float
    maximum_cumulative_loss: float
    slippage_ticks_per_side: float
    depth_penalty_ticks: float
    edge_buffer_ticks: float

    def __post_init__(self) -> None:
        for field in (
            "computation_latency_us",
            "order_latency_us",
            "observed_quote_max_age_us",
        ):
            value = getattr(self, field)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{field} must be a non-negative integer")
        if (
            isinstance(self.max_contracts, bool)
            or not isinstance(self.max_contracts, int)
            or self.max_contracts < 1
        ):
            raise ValueError("max_contracts must be a positive integer")
        if not 0.0 < self.max_displayed_participation <= 1.0:
            raise ValueError("max_displayed_participation must be in (0, 1]")
        if not isfinite(self.max_gross_notional) or self.max_gross_notional <= 0.0:
            raise ValueError("max_gross_notional must be finite and positive")
        if (
            not isfinite(self.maximum_cumulative_loss)
            or self.maximum_cumulative_loss <= 0.0
        ):
            raise ValueError("maximum_cumulative_loss must be finite and positive")
        for field in (
            "slippage_ticks_per_side",
            "depth_penalty_ticks",
            "edge_buffer_ticks",
        ):
            value = getattr(self, field)
            if not isfinite(value) or value < 0.0:
                raise ValueError(f"{field} must be finite and non-negative")


@dataclass(frozen=True, slots=True)
class NoTrade:
    event_id: str
    released_at: datetime
    reason: str
    predicted_late_log_return: float


@dataclass(frozen=True, slots=True)
class SimulatedTrade:
    event_id: str
    released_at: datetime
    direction: Direction
    quantity: int
    predicted_late_log_return: float
    observed_sequence: int
    entry_sequence: int
    exit_sequence: int
    entry_exchange_timestamp: datetime
    exit_exchange_timestamp: datetime
    entry_mid_ticks: float
    exit_mid_ticks: float
    gross_midpoint_pnl: float
    spread_cost: float
    slippage_cost: float
    fee_cost: float
    net_pnl: float
    entry_notional: float
    tick_value: float


ExecutionOutcome = NoTrade | SimulatedTrade


class ExecutionQuoteIndex:
    """Event/instrument quote arrays indexed by observation and exchange clocks."""

    def __init__(self, records: Iterable[ExecutionQuote]) -> None:
        grouped: dict[tuple[str, str], list[Quote]] = defaultdict(list)
        for record in records:
            grouped[(record.event_id, record.quote.instrument)].append(record.quote)
        self._exchange_quotes: dict[tuple[str, str], tuple[Quote, ...]] = {}
        self._exchange_times: dict[tuple[str, str], tuple[datetime, ...]] = {}
        self._receive_quotes: dict[tuple[str, str], tuple[Quote, ...]] = {}
        self._receive_times: dict[tuple[str, str], tuple[datetime, ...]] = {}
        for key, quotes in grouped.items():
            by_exchange = tuple(
                sorted(quotes, key=lambda quote: (quote.exchange_timestamp, quote.sequence))
            )
            by_receive = tuple(
                sorted(quotes, key=lambda quote: (quote.receive_timestamp, quote.sequence))
            )
            self._exchange_quotes[key] = by_exchange
            self._exchange_times[key] = tuple(quote.exchange_timestamp for quote in by_exchange)
            self._receive_quotes[key] = by_receive
            self._receive_times[key] = tuple(
                quote.receive_timestamp
                for quote in by_receive
                if quote.receive_timestamp is not None
            )

    def latest_received_at_or_before(
        self, event_id: str, instrument: str, target: datetime
    ) -> Quote | None:
        key = (event_id, instrument)
        times = self._receive_times.get(key, ())
        index = bisect_right(times, target) - 1
        if index < 0:
            return None
        return self._receive_quotes[key][index]

    def first_exchange_at_or_after(
        self, event_id: str, instrument: str, target: datetime
    ) -> Quote | None:
        key = (event_id, instrument)
        times = self._exchange_times.get(key, ())
        index = bisect_left(times, target)
        quotes = self._exchange_quotes.get(key, ())
        if index >= len(quotes):
            return None
        return quotes[index]


def _no_trade(prediction: FrozenPrediction, reason: str) -> NoTrade:
    return NoTrade(
        event_id=prediction.event_id,
        released_at=prediction.released_at,
        reason=reason,
        predicted_late_log_return=prediction.predicted_late_log_return,
    )


def _side_size(quote: Quote, direction: Direction, *, entry: bool) -> int:
    if (direction == "long" and entry) or (direction == "short" and not entry):
        return quote.ask_size
    return quote.bid_size


def simulate_prediction(
    prediction: FrozenPrediction,
    quotes: ExecutionQuoteIndex,
    spec: InstrumentExecutionSpec,
    config: ExecutionConfig,
    *,
    exit_horizon_ms: int,
) -> ExecutionOutcome:
    """Simulate one marketable round trip without midpoint fills or future sizing inputs."""

    if prediction.instrument != spec.instrument:
        raise ValueError("prediction instrument does not match execution specification")
    if exit_horizon_ms < 0:
        raise ValueError("exit_horizon_ms must be non-negative")
    observed = quotes.latest_received_at_or_before(
        prediction.event_id,
        prediction.instrument,
        prediction.signal_available_at,
    )
    if observed is None:
        return _no_trade(prediction, "missing_observable_quote")
    receive_timestamp = observed.receive_timestamp
    if receive_timestamp is None:
        raise AssertionError("execution index admitted a quote without receive time")
    quote_age_us = (
        prediction.signal_available_at - receive_timestamp
    ) // timedelta(microseconds=1)
    if quote_age_us > config.observed_quote_max_age_us:
        return _no_trade(prediction, "stale_observable_quote")

    direction: Direction = (
        "long" if prediction.predicted_late_log_return > 0.0 else "short"
    )
    predicted_edge_ticks = abs(expm1(prediction.predicted_late_log_return)) * (
        observed.mid_ticks_x2 / 2.0
    )
    estimated_round_trip_cost_ticks = (
        observed.ask_ticks
        - observed.bid_ticks
        + 2.0 * config.slippage_ticks_per_side
        + 2.0 * spec.fee_per_contract_per_side / spec.tick_value
        + config.edge_buffer_ticks
    )
    if predicted_edge_ticks <= estimated_round_trip_cost_ticks:
        return _no_trade(prediction, "predicted_edge_below_cost")

    decision_size = _side_size(observed, direction, entry=True)
    displayed_cap = floor(decision_size * config.max_displayed_participation)
    mid_ticks = observed.mid_ticks_x2 / 2.0
    notional_per_contract = mid_ticks * spec.tick_size * spec.contract_multiplier
    notional_cap = floor(config.max_gross_notional / notional_per_contract)
    quantity = min(config.max_contracts, displayed_cap, notional_cap)
    if quantity < 1:
        return _no_trade(prediction, "risk_or_liquidity_limit")

    entry_arrival = prediction.signal_available_at + timedelta(
        microseconds=config.computation_latency_us + config.order_latency_us
    )
    exit_arrival = prediction.released_at + timedelta(
        milliseconds=exit_horizon_ms,
        microseconds=config.order_latency_us,
    )
    if entry_arrival >= exit_arrival:
        return _no_trade(prediction, "entry_arrives_after_exit_deadline")
    entry = quotes.first_exchange_at_or_after(
        prediction.event_id, prediction.instrument, entry_arrival
    )
    if entry is None:
        return _no_trade(prediction, "missing_entry_quote")
    exit_quote = quotes.first_exchange_at_or_after(
        prediction.event_id, prediction.instrument, exit_arrival
    )
    if exit_quote is None:
        return _no_trade(prediction, "missing_exit_quote")
    if exit_quote.exchange_timestamp <= entry.exchange_timestamp:
        return _no_trade(prediction, "non_positive_holding_period")

    entry_mid = entry.mid_ticks_x2 / 2.0
    exit_mid = exit_quote.mid_ticks_x2 / 2.0
    sign = 1.0 if direction == "long" else -1.0
    gross_midpoint_pnl = sign * (exit_mid - entry_mid) * spec.tick_value * quantity
    if direction == "long":
        spread_ticks = (entry.ask_ticks - entry_mid) + (exit_mid - exit_quote.bid_ticks)
    else:
        spread_ticks = (entry_mid - entry.bid_ticks) + (exit_quote.ask_ticks - exit_mid)
    spread_cost = spread_ticks * spec.tick_value * quantity

    entry_capacity = floor(
        _side_size(entry, direction, entry=True) * config.max_displayed_participation
    )
    exit_capacity = floor(
        _side_size(exit_quote, direction, entry=False)
        * config.max_displayed_participation
    )
    depth_contract_sides = max(0, quantity - entry_capacity) + max(
        0, quantity - exit_capacity
    )
    slippage_cost = spec.tick_value * (
        2.0 * config.slippage_ticks_per_side * quantity
        + config.depth_penalty_ticks * depth_contract_sides
    )
    fee_cost = 2.0 * spec.fee_per_contract_per_side * quantity
    net_pnl = gross_midpoint_pnl - spread_cost - slippage_cost - fee_cost
    return SimulatedTrade(
        event_id=prediction.event_id,
        released_at=prediction.released_at,
        direction=direction,
        quantity=quantity,
        predicted_late_log_return=prediction.predicted_late_log_return,
        observed_sequence=observed.sequence,
        entry_sequence=entry.sequence,
        exit_sequence=exit_quote.sequence,
        entry_exchange_timestamp=entry.exchange_timestamp,
        exit_exchange_timestamp=exit_quote.exchange_timestamp,
        entry_mid_ticks=entry_mid,
        exit_mid_ticks=exit_mid,
        gross_midpoint_pnl=gross_midpoint_pnl,
        spread_cost=spread_cost,
        slippage_cost=slippage_cost,
        fee_cost=fee_cost,
        net_pnl=net_pnl,
        entry_notional=entry_mid * spec.tick_size * spec.contract_multiplier * quantity,
        tick_value=spec.tick_value,
    )


def simulate_backtest(
    predictions: Iterable[FrozenPrediction],
    quotes: Iterable[ExecutionQuote],
    spec: InstrumentExecutionSpec,
    config: ExecutionConfig,
    *,
    exit_horizon_ms: int,
) -> tuple[ExecutionOutcome, ...]:
    index = ExecutionQuoteIndex(quotes)
    outcomes: list[ExecutionOutcome] = []
    active_until: datetime | None = None
    cumulative_pnl = 0.0
    loss_limit_reached = False
    for prediction in sorted(predictions, key=lambda item: (item.released_at, item.event_id)):
        if loss_limit_reached:
            outcomes.append(_no_trade(prediction, "cumulative_loss_limit_reached"))
            continue
        outcome = simulate_prediction(
            prediction,
            index,
            spec,
            config,
            exit_horizon_ms=exit_horizon_ms,
        )
        if (
            isinstance(outcome, SimulatedTrade)
            and active_until is not None
            and outcome.entry_exchange_timestamp <= active_until
        ):
            outcomes.append(_no_trade(prediction, "overlapping_position"))
            continue
        outcomes.append(outcome)
        if isinstance(outcome, SimulatedTrade):
            active_until = outcome.exit_exchange_timestamp
            cumulative_pnl += outcome.net_pnl
            loss_limit_reached = cumulative_pnl <= -config.maximum_cumulative_loss
    return tuple(outcomes)


def summarize_backtest(outcomes: Iterable[ExecutionOutcome]) -> dict[str, Any]:
    ordered = tuple(sorted(outcomes, key=lambda outcome: (outcome.released_at, outcome.event_id)))
    if not ordered:
        raise ValueError("at least one execution outcome is required")
    trades = [outcome for outcome in ordered if isinstance(outcome, SimulatedTrade)]
    reasons = Counter(
        outcome.reason for outcome in ordered if isinstance(outcome, NoTrade)
    )
    cumulative = 0.0
    peak = 0.0
    maximum_drawdown = 0.0
    for trade in trades:
        cumulative += trade.net_pnl
        peak = max(peak, cumulative)
        maximum_drawdown = max(maximum_drawdown, peak - cumulative)
    total_quantity = sum(trade.quantity for trade in trades)
    total_net = sum(trade.net_pnl for trade in trades)
    total_notional = sum(trade.entry_notional for trade in trades)
    break_even_slippage = (
        total_net / sum(2.0 * trade.tick_value * trade.quantity for trade in trades)
        if trades
        else None
    )
    return {
        "average_net_pnl_per_trade": total_net / len(trades) if trades else None,
        "break_even_additional_slippage_ticks_per_side": break_even_slippage,
        "fee_cost": sum(trade.fee_cost for trade in trades),
        "gross_midpoint_pnl": sum(trade.gross_midpoint_pnl for trade in trades),
        "maximum_drawdown": maximum_drawdown,
        "net_pnl": total_net,
        "net_return_on_entry_notional": total_net / total_notional if total_notional else None,
        "no_trade_count": len(ordered) - len(trades),
        "no_trade_reasons": dict(sorted(reasons.items())),
        "prediction_count": len(ordered),
        "slippage_cost": sum(trade.slippage_cost for trade in trades),
        "spread_cost": sum(trade.spread_cost for trade in trades),
        "total_contracts": total_quantity,
        "trade_count": len(trades),
        "win_rate": (
            sum(trade.net_pnl > 0.0 for trade in trades) / len(trades) if trades else None
        ),
    }


def run_sensitivity_grid(
    predictions: Iterable[FrozenPrediction],
    quotes: Iterable[ExecutionQuote],
    spec: InstrumentExecutionSpec,
    base_config: ExecutionConfig,
    *,
    exit_horizon_ms: int,
    order_latencies_us: tuple[int, ...],
    slippage_ticks_per_side: tuple[float, ...],
) -> tuple[dict[str, Any], ...]:
    frozen_predictions = tuple(predictions)
    frozen_quotes = tuple(quotes)
    reports: list[dict[str, Any]] = []
    for latency in sorted(set(order_latencies_us)):
        for slippage in sorted(set(slippage_ticks_per_side)):
            config = replace(
                base_config,
                order_latency_us=latency,
                slippage_ticks_per_side=slippage,
            )
            outcomes = simulate_backtest(
                frozen_predictions,
                frozen_quotes,
                spec,
                config,
                exit_horizon_ms=exit_horizon_ms,
            )
            reports.append(
                {
                    "metrics": summarize_backtest(outcomes),
                    "order_latency_us": latency,
                    "slippage_ticks_per_side": slippage,
                }
            )
    return tuple(reports)


def outcome_to_dict(outcome: ExecutionOutcome) -> dict[str, Any]:
    common = {
        "event_id": outcome.event_id,
        "predicted_late_log_return": outcome.predicted_late_log_return,
        "released_at": format_timestamp(outcome.released_at),
    }
    if isinstance(outcome, NoTrade):
        return {**common, "outcome": "no_trade", "reason": outcome.reason}
    return {
        **common,
        "direction": outcome.direction,
        "entry_exchange_timestamp": format_timestamp(outcome.entry_exchange_timestamp),
        "entry_mid_ticks": outcome.entry_mid_ticks,
        "entry_notional": outcome.entry_notional,
        "entry_sequence": outcome.entry_sequence,
        "exit_exchange_timestamp": format_timestamp(outcome.exit_exchange_timestamp),
        "exit_mid_ticks": outcome.exit_mid_ticks,
        "exit_sequence": outcome.exit_sequence,
        "fee_cost": outcome.fee_cost,
        "gross_midpoint_pnl": outcome.gross_midpoint_pnl,
        "net_pnl": outcome.net_pnl,
        "observed_sequence": outcome.observed_sequence,
        "outcome": "trade",
        "quantity": outcome.quantity,
        "slippage_cost": outcome.slippage_cost,
        "spread_cost": outcome.spread_cost,
    }
