"""Saved fictional pulse-generator runs for the tabletop electronics exercise."""

import json
from itertools import combinations

import pandas as pd

from radar_rebels.database import open_reference

BOUNDS = ["rf_min_mhz", "rf_max_mhz", "width_min_us", "width_max_us"]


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


def run_summary(keys, method: str) -> pd.DataFrame:
    """Summarize the two bundled fictional runs, with equal weight per run and channel."""
    if method == "initial" or method == "repeat":
        return samples(keys, repeat=method == "repeat")
    if method != "mean":
        raise ValueError(f"Unknown bench summary: {method}")
    keys = None if keys is None else tuple(keys)
    runs = pd.concat([samples(keys), samples(keys, repeat=True)], ignore_index=True)
    return (
        runs.groupby(["key", "label"], as_index=False, sort=False)[BOUNDS]
        .mean()
        .round(6)
    )


def channel_rows(records: pd.DataFrame) -> pd.DataFrame:
    """Memberships can repeat a generator in the roster. Plot its bounds once."""
    return records.drop_duplicates("emitter_id")[
        ["emitter_id", "label", *BOUNDS]
    ].rename(columns={"emitter_id": "key"})


def shared_ranges(channels: pd.DataFrame) -> pd.DataFrame:
    """Intersect the rectangles displayed for this tabletop generator run."""
    regions = []
    for left, right in combinations(
        channels.sort_values("key").itertuples(index=False), 2
    ):
        rf_low = max(left.rf_min_mhz, right.rf_min_mhz)
        rf_high = min(left.rf_max_mhz, right.rf_max_mhz)
        width_low = max(left.width_min_us, right.width_min_us)
        width_high = min(left.width_max_us, right.width_max_us)
        if rf_low < rf_high and width_low < width_high:
            regions.append(
                (left.key, right.key, rf_low, rf_high, width_low, width_high)
            )
    return pd.DataFrame(regions, columns=["left_key", "right_key", *BOUNDS])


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
