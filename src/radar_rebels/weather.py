"""Read WXOBS desktop archives saved by the original prototype."""

import hashlib
import hmac
import json
import zlib

_MAGIC = b"WXOBS\x01"
_MAX_DOCUMENT_BYTES = 256_000


def read_snapshot(data: bytes) -> dict:
    """Read a WXOBS v1 snapshot and validate its envelope and integrity digest."""
    offset = len(_MAGIC) + hashlib.sha256().digest_size
    if not data.startswith(_MAGIC) or len(data) <= offset:
        raise ValueError("Unrecognized WXOBS file or version.")
    digest = data[len(_MAGIC) : offset]
    compressed = data[offset:]
    if not hmac.compare_digest(digest, hashlib.sha256(compressed).digest()):
        raise ValueError("WXOBS checksum mismatch.")
    try:
        decoder = zlib.decompressobj()
        raw = decoder.decompress(compressed, max_length=_MAX_DOCUMENT_BYTES)
        if not decoder.eof or decoder.unused_data:
            raise ValueError("Invalid or oversized WXOBS document.")
        document = json.loads(raw)
    except (zlib.error, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("Unreadable WXOBS document.") from exc
    if (
        not isinstance(document, dict)
        or document.get("format") != "WXOBS"
        or document.get("version") != 1
    ):
        raise ValueError("Invalid WXOBS document header.")
    return document
