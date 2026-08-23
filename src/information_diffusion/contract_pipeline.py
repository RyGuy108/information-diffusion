"""Deterministic point-in-time contract-selection workflow."""

from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Any

from information_diffusion.contracts import (
    ContractSelectionConfig,
    load_contract_metadata,
    select_contract,
    selection_to_dict,
)
from information_diffusion.events import load_events
from information_diffusion.storage import (
    archive_raw,
    atomic_write_text,
    canonical_json,
    sha256_bytes,
)

CONTRACT_PIPELINE_VERSION = "0.1.0"
SELECTION_FIELDS = (
    "event_id",
    "released_at",
    "product",
    "instrument",
    "listed_at",
    "last_trade_at",
    "first_notice_at",
    "tick_size",
    "contract_multiplier",
)


def build_contract_selections(
    events_path: Path,
    contracts_path: Path,
    output_dir: Path,
    config: ContractSelectionConfig,
) -> dict[str, Any]:
    archive_root = output_dir / "raw" / "sha256"
    event_digest, event_archive = archive_raw(events_path, archive_root)
    contract_digest, contract_archive = archive_raw(contracts_path, archive_root)
    events = load_events(events_path)
    contracts = load_contract_metadata(contracts_path)
    selections = tuple(select_contract(event, contracts, config) for event in events)

    target = io.StringIO(newline="")
    writer = csv.DictWriter(target, fieldnames=SELECTION_FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(selection_to_dict(selection) for selection in selections)
    selection_payload = target.getvalue()
    atomic_write_text(output_dir / "contract_selections.csv", selection_payload)

    manifest = {
        "configuration": {
            "minimum_days_to_first_notice": config.minimum_days_to_first_notice,
            "minimum_days_to_last_trade": config.minimum_days_to_last_trade,
            "product": config.product,
        },
        "counts": {
            "contracts": len(contracts),
            "events": len(events),
            "selections": len(selections),
        },
        "inputs": {
            "contracts": {
                "archive": contract_archive.relative_to(output_dir).as_posix(),
                "sha256": contract_digest,
            },
            "events": {
                "archive": event_archive.relative_to(output_dir).as_posix(),
                "sha256": event_digest,
            },
        },
        "outputs": {
            "contract_selections.csv": {
                "sha256": sha256_bytes(selection_payload.encode("utf-8"))
            }
        },
        "pipeline_version": CONTRACT_PIPELINE_VERSION,
        "schema_version": "1",
    }
    atomic_write_text(output_dir / "contract_manifest.json", f"{canonical_json(manifest)}\n")
    return manifest
