"""The emitter source contract: the Protocol and the column set of every frame.

All data behind this contract is SYNTHETIC / UNCLASSIFIED in this repository.
"""

from collections.abc import Iterable
from typing import Protocol, runtime_checkable

import pandas as pd

BOUNDS = [
    "rf_min_mhz",
    "rf_max_mhz",
    "pw_min_us",
    "pw_max_us",
    "pri_min_us",
    "pri_max_us",
]
MODE_COLUMNS = [
    "mode_id",
    "emitter_id",
    "system_id",
    "designator",
    "label",
    "function",
    "mode",
    "source",
    "revision",
    *BOUNDS,
    "erp_dbw",
    "scan",
    "site_count",
    "eob_ids",
    "last_observed",
    "source_reliability",
]
REGION_COLUMNS = [
    "region_id",
    "label",
    "center_lat",
    "center_lon",
    "zoom",
    "focus_countries",
    "eob_count",
]
EOB_COLUMNS = [
    "eob_id",
    "label",
    "description",
    "site_count",
    "system_count",
    "region_id",
]
SITE_COLUMNS = [
    "site_id",
    "label",
    "system_id",
    "designator",
    "system_name",
    "category",
    "lat",
    "lon",
    "threat_range_km",
    "eob_ids",
    "region_id",
    "antenna_height_m",
    "max_altitude_m",
]
EMITTER_COLUMNS = [
    "emitter_id",
    "system_id",
    "designator",
    "function",
    "label",
    "site_count",
    "eob_ids",
]
INTERCEPT_COLUMNS = [
    "intercept_id",
    "mode_id",
    "rf_mhz",
    "pw_us",
    "pri_us",
    "amplitude_dbm",
]
# Keys every dataset_info() must carry (a source may add more).
DATASET_INFO_KEYS = ["dataset_version", "classification", "as_of", "sha256"]


@runtime_checkable
class EmitterSource(Protocol):
    """A read-only provider of regions, EOBs, sites, emitters, modes and intercepts.

    Every method returns a DataFrame with (at least) the matching ``*_COLUMNS``;
    ``docs/data-contract.md`` describes the rows, units and validation rules.
    """

    def regions(self) -> pd.DataFrame:
        """All regions in display order (``REGION_COLUMNS``)."""
        ...

    def eobs(self, region_id: str | None = None) -> pd.DataFrame:
        """EOBs in display order, of one region when given (``EOB_COLUMNS``)."""
        ...

    def sites(
        self, eob_ids: Iterable[str] | None = None, *, region_id: str | None = None
    ) -> pd.DataFrame:
        """One row per site in any of the EOBs (None: all), sorted by site_id."""
        ...

    def emitters(self, eob_ids: Iterable[str]) -> pd.DataFrame:
        """One row per emitter whose system has a site in the EOBs."""
        ...

    def query_modes(
        self, eob_ids: Iterable[str], emitter_ids: Iterable[str] | None = None
    ) -> pd.DataFrame:
        """Every mode of the EOBs' emitters, optionally restricted to emitter_ids."""
        ...

    def intercepts(self, mode_ids: Iterable[str]) -> pd.DataFrame:
        """All intercepts of the given modes, ordered by intercept_id."""
        ...

    def dataset_info(self) -> dict[str, str]:
        """Dataset metadata, including ``DATASET_INFO_KEYS``."""
        ...
