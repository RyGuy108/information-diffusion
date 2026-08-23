from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from information_diffusion.contract_pipeline import build_contract_selections
from information_diffusion.contracts import (
    ContractMetadata,
    ContractSelectionConfig,
    load_contract_metadata,
    select_contract,
)
from information_diffusion.domain import Event

FIXTURES = Path(__file__).parent / "fixtures"


def event(released_at: datetime) -> Event:
    return Event(
        event_id="event-1",
        event_type="CPI",
        scheduled_at=released_at,
        released_at=released_at,
        actual=Decimal("3.1"),
        consensus=Decimal("3.0"),
        unit="percent_yoy",
        source="test",
        source_revision="v1",
        retrieved_at=datetime(2026, 1, 1, tzinfo=UTC),
    )


def test_front_contract_selection_uses_only_eligible_lifecycle_metadata() -> None:
    contracts = load_contract_metadata(FIXTURES / "contracts.csv")
    january = event(datetime(2025, 1, 15, 14, 30, tzinfo=UTC))
    march = event(datetime(2025, 3, 10, 14, 30, tzinfo=UTC))
    config = ContractSelectionConfig("ES", minimum_days_to_last_trade=20)

    assert select_contract(january, contracts, config).contract.instrument == "ESH25"
    assert select_contract(march, contracts, config).contract.instrument == "ESM25"


def test_first_notice_buffer_can_make_the_front_contract_ineligible() -> None:
    released_at = datetime(2025, 1, 15, tzinfo=UTC)
    contracts = (
        ContractMetadata(
            product="ZT",
            instrument="ZTH25",
            listed_at=datetime(2024, 9, 1, tzinfo=UTC),
            last_trade_at=datetime(2025, 3, 31, tzinfo=UTC),
            first_notice_at=datetime(2025, 1, 20, tzinfo=UTC),
            tick_size=Decimal("0.00390625"),
            contract_multiplier=Decimal("2000"),
        ),
        ContractMetadata(
            product="ZT",
            instrument="ZTM25",
            listed_at=datetime(2024, 12, 1, tzinfo=UTC),
            last_trade_at=datetime(2025, 6, 30, tzinfo=UTC),
            first_notice_at=datetime(2025, 4, 30, tzinfo=UTC),
            tick_size=Decimal("0.00390625"),
            contract_multiplier=Decimal("2000"),
        ),
    )

    selection = select_contract(
        event(released_at),
        contracts,
        ContractSelectionConfig("ZT", minimum_days_to_first_notice=10),
    )

    assert selection.contract.instrument == "ZTM25"


def test_selection_fails_instead_of_using_an_unlisted_contract() -> None:
    contracts = load_contract_metadata(FIXTURES / "contracts.csv")

    with pytest.raises(ValueError, match="no eligible contract"):
        select_contract(
            event(datetime(2024, 1, 15, tzinfo=UTC)),
            contracts,
            ContractSelectionConfig("ES"),
        )


def test_contract_selection_pipeline_is_deterministic(tmp_path: Path) -> None:
    output = tmp_path / "contracts"
    config = ContractSelectionConfig("ES")

    first = build_contract_selections(
        FIXTURES / "events.jsonl", FIXTURES / "contracts.csv", output, config
    )
    first_csv = (output / "contract_selections.csv").read_bytes()
    second = build_contract_selections(
        FIXTURES / "events.jsonl", FIXTURES / "contracts.csv", output, config
    )

    assert first == second
    assert (output / "contract_selections.csv").read_bytes() == first_csv
    assert first["counts"] == {"contracts": 2, "events": 1, "selections": 1}
