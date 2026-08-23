"""Deterministic serialization, hashing, atomic writes, and raw-byte archives."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any


def canonical_json(value: Any) -> str:
    """Serialize JSON with stable ordering and no non-standard numeric values."""

    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def atomic_write_bytes(path: Path, payload: bytes) -> None:
    """Replace one file atomically after its complete payload reaches disk."""

    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    temporary_path = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as target:
            target.write(payload)
            target.flush()
            os.fsync(target.fileno())
        os.replace(temporary_path, path)
    except BaseException:
        temporary_path.unlink(missing_ok=True)
        raise


def atomic_write_text(path: Path, text: str) -> None:
    atomic_write_bytes(path, text.encode("utf-8"))


def archive_raw(source_path: Path, archive_root: Path) -> tuple[str, Path]:
    """Archive exact source bytes by digest and verify any existing artifact."""

    payload = source_path.read_bytes()
    digest = sha256_bytes(payload)
    archive_path = archive_root / f"{digest}.bin"
    if archive_path.exists():
        actual_digest = sha256_file(archive_path)
        if actual_digest != digest:
            raise RuntimeError(
                f"corrupt content-addressed artifact {archive_path}: "
                f"expected {digest}, found {actual_digest}"
            )
    else:
        atomic_write_bytes(archive_path, payload)
    return digest, archive_path

