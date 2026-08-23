from pathlib import Path

import pytest

from information_diffusion.storage import archive_raw, sha256_bytes


def test_archive_raw_is_content_addressed_and_verified(tmp_path: Path) -> None:
    source = tmp_path / "input.bin"
    source.write_bytes(b"immutable source bytes")
    archive_root = tmp_path / "archive"

    digest, archived = archive_raw(source, archive_root)
    repeated_digest, repeated_path = archive_raw(source, archive_root)

    assert digest == sha256_bytes(b"immutable source bytes")
    assert archived.read_bytes() == b"immutable source bytes"
    assert (repeated_digest, repeated_path) == (digest, archived)


def test_archive_raw_rejects_corrupted_existing_artifact(tmp_path: Path) -> None:
    source = tmp_path / "input.bin"
    source.write_bytes(b"source")
    digest = sha256_bytes(b"source")
    archive_root = tmp_path / "archive"
    archive_root.mkdir()
    (archive_root / f"{digest}.bin").write_bytes(b"corrupt")

    with pytest.raises(RuntimeError, match="corrupt content-addressed artifact"):
        archive_raw(source, archive_root)

