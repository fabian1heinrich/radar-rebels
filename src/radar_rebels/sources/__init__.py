"""Swappable emitter data sources behind one contract (SYNTHETIC / UNCLASSIFIED here).

``get_source()`` picks the source from the environment variable
``RADAR_REBELS_SOURCE``:

- unset or empty: the bundled synthetic SQLite database;
- ``sqlite:///absolute/path/emitters.sqlite``: another SQLite file with the same schema.

Anything else raises ``ValueError``. See ``docs/data-contract.md``.
"""

import os
from functools import cache
from pathlib import Path
from urllib.parse import unquote, urlsplit

from radar_rebels.sources.base import EmitterSource
from radar_rebels.sources.sqlite import BUNDLED_DATABASE, SQLiteSource
from radar_rebels.sources.validation import DataContractError

ENV_VAR = "RADAR_REBELS_SOURCE"
SUPPORTED_SCHEMES = ("sqlite:///<absolute path>",)

__all__ = [
    "BUNDLED_DATABASE",
    "ENV_VAR",
    "DataContractError",
    "EmitterSource",
    "SQLiteSource",
    "get_source",
    "reset_source",
    "source_from_spec",
]


def _unsupported(spec: str, reason: str) -> ValueError:
    return ValueError(
        f"Unsupported {ENV_VAR}={spec!r}: {reason}. Supported: unset (bundled "
        f"synthetic database) or {', '.join(SUPPORTED_SCHEMES)}."
    )


@cache
def source_from_spec(spec: str | None) -> EmitterSource:
    """Build (once per spec) the source a ``RADAR_REBELS_SOURCE`` value names."""
    if spec is None or not spec.strip():
        return SQLiteSource(BUNDLED_DATABASE)
    spec = spec.strip()
    parts = urlsplit(spec)
    if parts.scheme != "sqlite":
        raise _unsupported(spec, f"unknown scheme {parts.scheme or '(none)'!r}")
    if parts.netloc or parts.query or parts.fragment:
        raise _unsupported(spec, "expected sqlite:/// followed by an absolute path")
    path = Path(unquote(parts.path))
    if not path.is_absolute() or path == Path("/"):
        raise _unsupported(spec, "the SQLite path must be absolute")
    return SQLiteSource(path)


def get_source() -> EmitterSource:
    """The active source, cached per value of ``RADAR_REBELS_SOURCE``."""
    return source_from_spec(os.environ.get(ENV_VAR))


def reset_source() -> None:
    """Forget the cached sources (tests, or after changing the file behind a spec)."""
    source_from_spec.cache_clear()
