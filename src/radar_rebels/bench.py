"""Saved fictional pulse-generator runs for the tabletop electronics exercise."""

import json

import pandas as pd

from radar_rebels.database import open_reference


def samples(keys=None, *, repeat: bool = False) -> pd.DataFrame:
    with open_reference() as db:
        table = "bench_repeat_samples" if repeat else "bench_samples"
        keys_json = None if keys is None else json.dumps(list(keys))
        return pd.read_sql_query(
            f"""SELECT s.key, s.label, r.rf_min_mhz, r.rf_max_mhz, r.width_min_us, r.width_max_us
                FROM bench_samples s JOIN {table} r USING (key)
                WHERE ? IS NULL OR s.key IN (SELECT value FROM json_each(?))
                ORDER BY s.key""",
            db,
            params=(keys_json, keys_json),
        )


def overlaps(*, repeat: bool = False) -> pd.DataFrame:
    """The two saved runs each have their own hand-authored chart annotations."""
    with open_reference() as db:
        table = "bench_repeat_overlaps" if repeat else "bench_overlaps"
        return pd.read_sql_query(
            f"""SELECT left_key, right_key, rf_min_mhz, rf_max_mhz, width_min_us, width_max_us
                FROM {table} ORDER BY left_key, right_key""",
            db,
        )


def rosters() -> dict[str, str]:
    with open_reference() as db:
        return dict(
            db.execute("SELECT eob_id, label FROM bench_rosters ORDER BY eob_id")
        )


def emitters(eobs=None) -> pd.DataFrame:
    chosen = list(rosters() if eobs is None else eobs)
    with open_reference() as db:
        rows = pd.read_sql_query(
            """SELECT s.key AS emitter_id, s.label, m.eob_id
               FROM bench_samples s JOIN bench_memberships m ON m.channel=s.key
               WHERE m.eob_id IN (SELECT value FROM json_each(?))
               ORDER BY s.key, m.eob_id""",
            db,
            params=(json.dumps(chosen),),
        )
    return rows.groupby(["emitter_id", "label"], sort=False, as_index=False).agg(
        eob_ids=("eob_id", tuple)
    )
