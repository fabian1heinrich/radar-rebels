"""Example radar-rebels job plugin. All data is SYNTHETIC / UNCLASSIFIED.

Load it without installing anything:

    PYTHONPATH=examples/plugins RADAR_REBELS_JOB_MODULES=rr_example_jobs \
        python -m radar_rebels.cli jobs

See docs/plugins.md.
"""

from __future__ import annotations

import pandas as pd

from radar_rebels.pipeline import Param, StepOutput, register_job


@register_job(
    "drop_sparse",
    "Drop modes with too few intercepts",
    "Removes modes backed by fewer intercepts than the minimum, together with their "
    "intercepts, so thinly observed records do not reach the mission data file.",
    params=(
        Param(
            "min_intercepts",
            "int",
            5,
            "Minimum intercepts",
            help="Modes with fewer intercepts than this are dropped.",
            min=0,
            max=1000,
            step=1,
        ),
    ),
    order=25,  # after outlier removal (20), before range tightening (30)
    version="1",
)
def drop_sparse(
    modes: pd.DataFrame, intercepts: pd.DataFrame, *, min_intercepts: int = 5
) -> StepOutput:
    counts = modes["mode_id"].map(intercepts["mode_id"].value_counts())
    counts = counts.fillna(0).astype(int)
    keep = counts >= min_intercepts
    out = modes[keep].reset_index(drop=True)
    kept_inter = intercepts[intercepts["mode_id"].isin(out["mode_id"])]
    details = pd.DataFrame(
        {
            "mode_id": modes.loc[~keep, "mode_id"],
            "designator": modes.loc[~keep, "designator"],
            "intercepts": counts[~keep],
        }
    ).reset_index(drop=True)
    summary = (
        f"Dropped {int((~keep).sum())} of {len(modes)} modes with fewer than "
        f"{min_intercepts} intercepts."
    )
    return StepOutput(out, kept_inter.reset_index(drop=True), summary, details)
