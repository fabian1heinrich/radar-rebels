import json
import zlib
from hashlib import sha256

import pytest

from radar_rebels import weather


def test_existing_desktop_archive_is_still_readable():
    document = {"format": "WXOBS", "version": 1, "stations": []}
    payload = zlib.compress(json.dumps(document).encode())
    archive = b"WXOBS\x01" + sha256(payload).digest() + payload
    assert weather.read_snapshot(archive) == document
    with pytest.raises(ValueError, match="checksum"):
        weather.read_snapshot(archive[:-1] + bytes([archive[-1] ^ 1]))


@pytest.mark.parametrize(
    "compressed",
    [
        zlib.compress(json.dumps({"version": 1}).encode()),
        zlib.compress(b" " * 256_001),
        zlib.compress(b"{}") + b"leftover",
        b"broken",
    ],
)
def test_reader_rejects_invalid_snapshot_payloads(compressed):
    envelope = b"WXOBS\x01" + sha256(compressed).digest() + compressed
    with pytest.raises(ValueError):
        weather.read_snapshot(envelope)
