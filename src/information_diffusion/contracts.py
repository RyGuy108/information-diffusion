"""Point-in-time futures contract metadata and causal front-contract selection."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path

from information_diffusion.domain import Event, format_timestamp, parse_timestamp

CONTRACT_FIELDS = {
    "product",
    "instrument",
    "listed_at",
    "last_trade_at",
    "first_notice_at",
    "tick_size",
    "contract_multiplier",
}


def _text(value: str, *, field: str) -> str:
    if not isinstance(value, str) or not value or value.strip() != value:
        raise ValueError(f"{field} must be non-empty without surrounding whitespace")
    return value


def _positive_decimal(value: str, *, field: str) -> Decimal:
    try:
        parsed = Decimal(value)
    except (TypeError, InvalidOperation) as exc:
        raise ValueError(f"{field} must be a decimal") from exc
    if not parsed.is_finite() or parsed <= 0:
        raise ValueError(f"{field} must be finite and positive")
    return parsed


def _require_utc(value: datetime, *, field: str) -> None:
    if not isinstance(value, datetime):
        raise ValueError(f"{field} must be a datetime")
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    if value.utcoffset().total_seconds() != 0:
        raise ValueError(f"{field} must be normalized to UTC")


@dataclass(frozen=True, slots=True)
class ContractMetadata:
    """Lifecycle and economics known before an event-time selection decision."""

    product: str
    instrument: str
    listed_at: datetime
    last_trade_at: datetime
    first_notice_at: datetime | None
    tick_size: Decimal
    contract_multiplier: Decimal

    def __post_init__(self) -> None:
        _text(self.product, field="product")
        _text(self.instrument, field="instrument")
        _require_utc(self.listed_at, field="listed_at")
        _require_utc(self.last_trade_at, field="last_trade_at")
        if self.first_notice_at is not None:
            _require_utc(self.first_notice_at, field="first_notice_at")
        if self.listed_at >= self.last_trade_at:
            raise ValueError("listed_at must precede last_trade_at")
        if self.first_notice_at is not None and not (
            self.listed_at < self.first_notice_at <= self.last_trade_at
        ):
            raise ValueError("first_notice_at must be after listing and no later than last trade")
        for field in ("tick_size", "contract_multiplier"):
            value = getattr(self, field)
            if not isinstance(value, Decimal) or not value.is_finite() or value <= 0:
                raise ValueError(f"{field} must be a finite positive Decimal")


@dataclass(frozen=True, slots=True)
class ContractSelectionConfig:
    product: str
    minimum_days_to_last_trade: int = 5
    minimum_days_to_first_notice: int = 5

    def __post_init__(self) -> None:
        _text(self.product, field="product")
        for field in ("minimum_days_to_last_trade", "minimum_days_to_first_notice"):
            value = getattr(self, field)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{field} must be a non-negative integer")


@dataclass(frozen=True, slots=True)
class ContractSelection:
    event_id: str
    released_at: datetime
    contract: ContractMetadata


def load_contract_metadata(path: Path) -> tuple[ContractMetadata, ...]:
    contracts: list[ContractMetadata] = []
    seen: set[str] = set()
    with path.open("r", encoding="utf-8", newline="") as source:
        reader = csv.DictReader(source)
        actual = set(reader.fieldnames or [])
        if actual != CONTRACT_FIELDS:
            raise ValueError(
                f"{path}: invalid contract columns; "
                f"missing={sorted(CONTRACT_FIELDS - actual)}, "
                f"unknown={sorted(actual - CONTRACT_FIELDS)}"
            )
        for line_number, record in enumerate(reader, start=2):
            try:
                first_notice = record["first_notice_at"]
                contract = ContractMetadata(
                    product=_text(record["product"], field="product"),
                    instrument=_text(record["instrument"], field="instrument"),
                    listed_at=parse_timestamp(record["listed_at"], field="listed_at"),
                    last_trade_at=parse_timestamp(
                        record["last_trade_at"], field="last_trade_at"
                    ),
                    first_notice_at=(
                        parse_timestamp(first_notice, field="first_notice_at")
                        if first_notice
                        else None
                    ),
                    tick_size=_positive_decimal(record["tick_size"], field="tick_size"),
                    contract_multiplier=_positive_decimal(
                        record["contract_multiplier"], field="contract_multiplier"
                    ),
                )
            except (TypeError, ValueError) as exc:
                raise ValueError(f"{path}:{line_number}: {exc}") from exc
            if contract.instrument in seen:
                raise ValueError(f"{path}:{line_number}: duplicate instrument")
            seen.add(contract.instrument)
            contracts.append(contract)
    if not contracts:
        raise ValueError(f"{path}: no contract metadata found")
    return tuple(
        sorted(
            contracts,
            key=lambda contract: (
                contract.product,
                contract.last_trade_at,
                contract.instrument,
            ),
        )
    )


def select_contract(
    event: Event,
    contracts: tuple[ContractMetadata, ...],
    config: ContractSelectionConfig,
) -> ContractSelection:
    """Select the earliest-expiring eligible contract using only event-time metadata."""

    last_trade_buffer = timedelta(days=config.minimum_days_to_last_trade)
    first_notice_buffer = timedelta(days=config.minimum_days_to_first_notice)
    eligible = [
        contract
        for contract in contracts
        if contract.product == config.product
        and contract.listed_at <= event.released_at
        and event.released_at + last_trade_buffer <= contract.last_trade_at
        and (
            contract.first_notice_at is None
            or event.released_at + first_notice_buffer <= contract.first_notice_at
        )
    ]
    if not eligible:
        raise ValueError(
            f"event {event.event_id} has no eligible contract for product {config.product}"
        )
    selected = min(eligible, key=lambda contract: (contract.last_trade_at, contract.instrument))
    return ContractSelection(
        event_id=event.event_id,
        released_at=event.released_at,
        contract=selected,
    )


def selection_to_dict(selection: ContractSelection) -> dict[str, str]:
    contract = selection.contract
    return {
        "contract_multiplier": format(contract.contract_multiplier, "f"),
        "event_id": selection.event_id,
        "first_notice_at": (
            format_timestamp(contract.first_notice_at)
            if contract.first_notice_at is not None
            else ""
        ),
        "instrument": contract.instrument,
        "last_trade_at": format_timestamp(contract.last_trade_at),
        "listed_at": format_timestamp(contract.listed_at),
        "product": contract.product,
        "released_at": format_timestamp(selection.released_at),
        "tick_size": format(contract.tick_size, "f"),
    }
