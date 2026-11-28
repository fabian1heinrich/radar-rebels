"""Prepared fictional EOBs and their schematic emitter rosters."""

import json
from collections.abc import Iterable

import pandas as pd

from radar_rebels.database import open_reference


def regions() -> pd.DataFrame:
    """Return the broad areas covered by the local exercise maps."""
    with open_reference() as db:
        return pd.read_sql_query(
            "SELECT region_id, label FROM exercise_regions ORDER BY position", db
        )


def eobs(region_id: str) -> pd.DataFrame:
    """List an area's prepared EOBs with the number of emitters in each."""
    with open_reference() as db:
        return pd.read_sql_query(
            """SELECT e.eob_id, e.label, count(m.emitter_id) AS emitter_count
               FROM exercise_eobs e
               LEFT JOIN exercise_memberships m USING (region_id, eob_id)
               WHERE e.region_id = ?
               GROUP BY e.eob_id, e.label, e.position
               ORDER BY e.position""",
            db,
            params=(region_id,),
        )


def emitters(region_id: str, eob_ids: Iterable[str]) -> pd.DataFrame:
    """Read one marker per selected emitter in this region, with its EOB memberships."""
    selected = [eob_ids] if isinstance(eob_ids, str) else list(eob_ids)
    with open_reference() as db:
        rows = pd.read_sql_query(
            """SELECT e.emitter_id, e.label, e.schematic_slot AS slot, l.eob_id
               FROM exercise_emitters e
               JOIN exercise_memberships m USING (region_id, emitter_id)
               JOIN exercise_eobs l USING (region_id, eob_id)
               WHERE e.region_id = ?
                 AND l.eob_id IN (SELECT value FROM json_each(?))
               ORDER BY e.schematic_slot, l.position""",
            db,
            params=(region_id, json.dumps(selected)),
        )
    return rows.groupby(
        ["emitter_id", "label", "slot"], sort=False, as_index=False
    ).agg(eob_ids=("eob_id", tuple))


def record_details(region_id: str, ids: Iterable[str]) -> pd.DataFrame:
    """Read the local register metadata for the IDs returned by an exercise query."""
    with open_reference() as db:
        return pd.read_sql_query(
            """SELECT emitter_id, source_batch, revision FROM exercise_record_details
               WHERE region_id = ? AND emitter_id IN (SELECT value FROM json_each(?))""",
            db,
            params=(region_id, json.dumps(list(ids))),
        )
