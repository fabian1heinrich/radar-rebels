"""Fictional pulse-generator examples for the electronics measurement chart."""

import pandas as pd

from radar_rebels.database import open_reference


def samples() -> pd.DataFrame:
    """Read the five labelled generator envelopes in bench-channel order."""
    with open_reference() as db:
        return pd.read_sql_query(
            """SELECT key, label, rf_min_mhz, rf_max_mhz, width_min_us, width_max_us
               FROM bench_samples ORDER BY key""",
            db,
        )


def overlaps() -> pd.DataFrame:
    """Read the authored overlap annotations for the five example channels."""
    with open_reference() as db:
        return pd.read_sql_query(
            """SELECT left_key, right_key, rf_min_mhz, rf_max_mhz, width_min_us, width_max_us
               FROM bench_overlaps ORDER BY left_key, right_key""",
            db,
        )


def rosters() -> dict[str, str]:
    with open_reference() as db:
        return dict(
            db.execute("SELECT eob_id, label FROM bench_rosters ORDER BY eob_id")
        )


def emitters() -> pd.DataFrame:
    with open_reference() as db:
        rows = pd.read_sql_query(
            """SELECT s.key AS emitter_id, s.label, m.eob_id
               FROM bench_samples s JOIN bench_memberships m ON m.channel=s.key
               ORDER BY s.key, m.eob_id""",
            db,
        )
    return rows.groupby(["emitter_id", "label"], sort=False, as_index=False).agg(
        eob_ids=("eob_id", tuple)
    )
