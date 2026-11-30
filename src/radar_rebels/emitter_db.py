"""Stable facade over the active emitter source (SYNTHETIC / UNCLASSIFIED).

Every function delegates to ``radar_rebels.sources.get_source()`` (the bundled SQLite
database unless ``RADAR_REBELS_SOURCE`` names another one), checks the result against
the data contract and returns exactly the contract columns. A source that breaks the
contract raises ``DataContractError`` listing every issue.
"""

import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path

import pandas as pd

from radar_rebels.sources import SQLiteSource, get_source
from radar_rebels.sources.base import (
    BOUNDS,
    EMITTER_COLUMNS,
    EOB_COLUMNS,
    INTERCEPT_COLUMNS,
    MODE_COLUMNS,
    REGION_COLUMNS,
    SITE_COLUMNS,
)
from radar_rebels.sources.validation import (
    DataContractError,
    validate_dataset_info,
    validate_frame,
)

DATABASE = Path(__file__).parent / "assets" / "emitters.sqlite"

__all__ = [
    "BOUNDS",
    "DATABASE",
    "EMITTER_COLUMNS",
    "EOB_COLUMNS",
    "INTERCEPT_COLUMNS",
    "MODE_COLUMNS",
    "REGION_COLUMNS",
    "SITE_COLUMNS",
    "DataContractError",
    "dataset_info",
    "emitters",
    "eobs",
    "intercepts",
    "open_db",
    "query_modes",
    "regions",
    "sites",
]


@contextmanager
def open_db() -> Iterator[sqlite3.Connection]:
    """Open the active SQLite database (the bundled one by default) read-only."""
    source = get_source()
    if not isinstance(source, SQLiteSource):
        raise TypeError(
            f"open_db() needs a SQLite source, the active one is {source!r}"
        )
    with source.connect() as db:
        yield db


def _as_list(values: Iterable[str] | str) -> list[str]:
    return [values] if isinstance(values, str) else list(values)


def _checked(kind: str, frame: pd.DataFrame, columns: list[str]) -> pd.DataFrame:
    """Validate a source frame and keep exactly the contract columns, in order."""
    return validate_frame(kind, frame)[columns]


def dataset_info() -> dict[str, str]:
    """The source's metadata (meta rows, ``as_of``) plus the SHA-256 of its data."""
    return validate_dataset_info(get_source().dataset_info())


def regions() -> pd.DataFrame:
    """List the exercise regions in position order with their EOB counts."""
    return _checked("regions", get_source().regions(), REGION_COLUMNS)


def eobs(region_id: str | None = None) -> pd.DataFrame:
    """List the EOBs (of one region when given) in position order with counts."""
    return _checked("eobs", get_source().eobs(region_id), EOB_COLUMNS)


def sites(
    eob_ids: Iterable[str] | None = None, *, region_id: str | None = None
) -> pd.DataFrame:
    """One row per site in any of the EOBs (None means all), with its EOB tuple.

    ``region_id`` additionally restricts the result to one region.
    """
    selected = None if eob_ids is None else _as_list(eob_ids)
    frame = get_source().sites(selected, region_id=region_id)
    return _checked("sites", frame, SITE_COLUMNS)


def emitters(eob_ids: Iterable[str]) -> pd.DataFrame:
    """One row per emitter whose system has a site in the given EOBs."""
    frame = get_source().emitters(_as_list(eob_ids))
    return _checked("emitters", frame, EMITTER_COLUMNS)


def query_modes(
    eob_ids: Iterable[str], emitter_ids: Iterable[str] | None = None
) -> pd.DataFrame:
    """Every mode of the EOBs' emitters, optionally restricted to emitter_ids."""
    restrict = None if emitter_ids is None else _as_list(emitter_ids)
    frame = get_source().query_modes(_as_list(eob_ids), restrict)
    return _checked("modes", frame, MODE_COLUMNS)


def intercepts(mode_ids: Iterable[str]) -> pd.DataFrame:
    """All intercepts of the given modes, ordered by intercept_id."""
    frame = get_source().intercepts(_as_list(mode_ids))
    return _checked("intercepts", frame, INTERCEPT_COLUMNS)
