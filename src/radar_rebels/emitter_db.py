"""Read-only access to the synthetic emitter database (SYNTHETIC / UNCLASSIFIED)."""

import hashlib
import json
import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path

import pandas as pd

DATABASE = Path(__file__).parent / "assets" / "emitters.sqlite"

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


@contextmanager
def open_db() -> Iterator[sqlite3.Connection]:
    """Open the shipped database read-only and immutable."""
    db = sqlite3.connect(f"file:{DATABASE}?mode=ro&immutable=1", uri=True)
    try:
        yield db
    finally:
        db.close()


def dataset_info() -> dict[str, str]:
    """Return the meta rows plus the SHA-256 of the database file."""
    with open_db() as db:
        info = dict(db.execute("SELECT key, value FROM meta ORDER BY key"))
    info["sha256"] = hashlib.sha256(DATABASE.read_bytes()).hexdigest()
    return info


def _as_list(values: Iterable[str] | str) -> list[str]:
    return [values] if isinstance(values, str) else list(values)


def _empty(columns: list[str]) -> pd.DataFrame:
    return pd.DataFrame({column: [] for column in columns})


def regions() -> pd.DataFrame:
    """List the exercise regions in position order with their EOB counts."""
    with open_db() as db:
        rows = pd.read_sql_query(
            """SELECT r.region_id, r.label, r.center_lat, r.center_lon, r.zoom,
                      r.focus_countries, count(e.eob_id) AS eob_count
               FROM regions r LEFT JOIN eobs e USING (region_id)
               GROUP BY r.region_id, r.label, r.center_lat, r.center_lon, r.zoom,
                        r.focus_countries, r.position
               ORDER BY r.position""",
            db,
        )
    rows["focus_countries"] = rows["focus_countries"].map(
        lambda text: tuple(text.split(","))
    )
    return rows


def eobs(region_id: str | None = None) -> pd.DataFrame:
    """List the EOBs (of one region when given) in position order with counts."""
    with open_db() as db:
        return pd.read_sql_query(
            """SELECT e.eob_id, e.label, e.description,
                      count(DISTINCT es.site_id) AS site_count,
                      count(DISTINCT s.system_id) AS system_count,
                      e.region_id
               FROM eobs e
               LEFT JOIN eob_sites es USING (eob_id)
               LEFT JOIN sites s USING (site_id)
               WHERE ?1 IS NULL OR e.region_id = ?1
               GROUP BY e.eob_id, e.label, e.description, e.position, e.region_id
               ORDER BY e.position""",
            db,
            params=(region_id,),
        )


def _site_memberships(
    db: sqlite3.Connection, eob_ids: list[str] | None, region_id: str | None
) -> pd.DataFrame:
    """One row per (site, requested EOB), EOBs in position order."""
    selected = json.dumps(eob_ids) if eob_ids is not None else None
    return pd.read_sql_query(
        """SELECT s.site_id, s.label, s.system_id, y.designator,
                  y.name AS system_name, y.category, s.lat, s.lon,
                  y.threat_range_km, e.eob_id, e.region_id
           FROM sites s
           JOIN systems y USING (system_id)
           JOIN eob_sites es USING (site_id)
           JOIN eobs e USING (eob_id)
           WHERE (?1 IS NULL OR e.eob_id IN (SELECT value FROM json_each(?1)))
             AND (?2 IS NULL OR e.region_id = ?2)
           ORDER BY e.position, s.site_id""",
        db,
        params=(selected, region_id),
    )


def sites(
    eob_ids: Iterable[str] | None = None, *, region_id: str | None = None
) -> pd.DataFrame:
    """One row per site in any of the EOBs (None means all), with its EOB tuple.

    ``region_id`` additionally restricts the result to one region.
    """
    selected = None if eob_ids is None else _as_list(eob_ids)
    if selected is not None and not selected:
        return _empty(SITE_COLUMNS)
    with open_db() as db:
        rows = _site_memberships(db, selected, region_id)
    if rows.empty:
        return _empty(SITE_COLUMNS)
    keys = [c for c in SITE_COLUMNS if c != "eob_ids"]
    grouped = rows.groupby(keys, sort=False, as_index=False).agg(
        eob_ids=("eob_id", tuple)
    )
    return grouped.sort_values("site_id", kind="stable").reset_index(drop=True)[
        SITE_COLUMNS
    ]


def _emitter_scope(db: sqlite3.Connection, eob_ids: list[str]) -> pd.DataFrame:
    """Emitters whose system has a site in the EOBs: site_count and EOB tuple."""
    rows = pd.read_sql_query(
        """SELECT m.emitter_id, es.site_id, e.eob_id, e.position
           FROM emitters m
           JOIN sites s USING (system_id)
           JOIN eob_sites es USING (site_id)
           JOIN eobs e USING (eob_id)
           WHERE e.eob_id IN (SELECT value FROM json_each(?))""",
        db,
        params=(json.dumps(eob_ids),),
    )
    if rows.empty:
        return pd.DataFrame({"emitter_id": [], "site_count": [], "eob_ids": []}).astype(
            {"emitter_id": object, "site_count": "int64", "eob_ids": object}
        )
    counts = rows.groupby("emitter_id")["site_id"].nunique().rename("site_count")
    ordered = rows[["emitter_id", "eob_id", "position"]].drop_duplicates()
    ordered = ordered.sort_values(["emitter_id", "position"])
    tuples = ordered.groupby("emitter_id")["eob_id"].agg(tuple).rename("eob_ids")
    return pd.concat([counts, tuples], axis=1).reset_index()


def emitters(eob_ids: Iterable[str]) -> pd.DataFrame:
    """One row per emitter whose system has a site in the given EOBs."""
    selected = _as_list(eob_ids)
    if not selected:
        return _empty(EMITTER_COLUMNS)
    with open_db() as db:
        scope = _emitter_scope(db, selected)
        details = pd.read_sql_query(
            """SELECT m.emitter_id, m.system_id, y.designator, m.function, m.label
               FROM emitters m JOIN systems y USING (system_id)""",
            db,
        )
    if scope.empty:
        return _empty(EMITTER_COLUMNS)
    merged = details.merge(scope, on="emitter_id")
    return merged.sort_values(["system_id", "emitter_id"]).reset_index(drop=True)[
        EMITTER_COLUMNS
    ]


def query_modes(
    eob_ids: Iterable[str], emitter_ids: Iterable[str] | None = None
) -> pd.DataFrame:
    """Every mode of the EOBs' emitters, optionally restricted to emitter_ids."""
    selected = _as_list(eob_ids)
    restrict = None if emitter_ids is None else _as_list(emitter_ids)
    if not selected or restrict is not None and not restrict:
        return _empty(MODE_COLUMNS)
    with open_db() as db:
        scope = _emitter_scope(db, selected)
        modes = pd.read_sql_query(
            """SELECT d.mode_id, d.emitter_id, m.system_id, y.designator, m.label,
                      m.function, d.mode, d.source, d.revision,
                      d.rf_min_mhz, d.rf_max_mhz, d.pw_min_us, d.pw_max_us,
                      d.pri_min_us, d.pri_max_us, d.erp_dbw, d.scan
               FROM modes d
               JOIN emitters m USING (emitter_id)
               JOIN systems y USING (system_id)""",
            db,
        )
    if scope.empty:
        return _empty(MODE_COLUMNS)
    merged = modes.merge(scope, on="emitter_id")
    if restrict is not None:
        merged = merged[merged["emitter_id"].isin(restrict)]
    if merged.empty:
        return _empty(MODE_COLUMNS)
    merged = merged.sort_values(
        ["system_id", "emitter_id", "mode", "source", "mode_id"]
    )
    return merged.reset_index(drop=True)[MODE_COLUMNS]


def intercepts(mode_ids: Iterable[str]) -> pd.DataFrame:
    """All intercepts of the given modes, ordered by intercept_id."""
    selected = _as_list(mode_ids)
    if not selected:
        return _empty(INTERCEPT_COLUMNS)
    with open_db() as db:
        rows = pd.read_sql_query(
            """SELECT intercept_id, mode_id, rf_mhz, pw_us, pri_us, amplitude_dbm
               FROM intercepts
               WHERE mode_id IN (SELECT value FROM json_each(?))
               ORDER BY intercept_id""",
            db,
            params=(json.dumps(selected),),
        )
    return rows if not rows.empty else _empty(INTERCEPT_COLUMNS)
