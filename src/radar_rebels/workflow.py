"""Exercise scope, queried membership rows and desktop dataframe preparation."""

import gzip

import pandas as pd

from radar_rebels import bench, regional_eobs

# The order here is also the order in which jobs are shown.
JOBS = {
    "merge": (
        "Merge roster entries",
        "Keep one row per emitter and retain its selected EOB memberships.",
    ),
    "counts": (
        "Count EOB memberships",
        "Count distinct lists per emitter and flag shared entries.",
    ),
    "repeat": (
        "Replay bench measurements",
        "Load the repeat readings for the queried lab generators.",
    ),
    "pairs": (
        "Mark shared bench ranges",
        "Label the generator pairs marked in the selected bench run.",
    ),
    "echo": (
        "Echo Prism · simulated AI",
        "Add a scripted review of list membership for each emitter.",
    ),
}
BOUNDS = ["rf_min_mhz", "rf_max_mhz", "width_min_us", "width_max_us"]


def areas() -> dict[str, str]:
    return {
        **regional_eobs.regions().set_index("region_id").label.to_dict(),
        "bench": "Signal bench (lab)",
    }


def lists(area: str) -> dict[str, str]:
    if area == "bench":
        return bench.rosters()
    return regional_eobs.eobs(area).set_index("eob_id").label.to_dict()


def roster(area: str, eobs) -> pd.DataFrame:
    if area == "bench":
        return bench.emitters(eobs)
    return regional_eobs.emitters(area, eobs)


def query_records(area: str, selected: pd.DataFrame) -> pd.DataFrame:
    """Resolve scoped roster entries into one source row per membership."""
    records = selected[["emitter_id", "label", "eob_ids"]].explode(
        "eob_ids", ignore_index=True
    )
    records = records.rename(columns={"eob_ids": "eob"})
    if area == "bench":
        measurements = bench.samples(selected.emitter_id).rename(
            columns={"key": "emitter_id"}
        )
        details = measurements[["emitter_id", *BOUNDS]]
    else:
        details = regional_eobs.record_details(area, selected.emitter_id)
    return records.merge(details, on="emitter_id", validate="many_to_one")


def prepare(records: pd.DataFrame, jobs: tuple[str, ...]) -> pd.DataFrame:
    result = records.copy()
    counts = records.groupby("emitter_id").eob.nunique()
    if "merge" in jobs:
        memberships = records.groupby("emitter_id", sort=False).eob.agg(" / ".join)
        result = result.drop_duplicates("emitter_id").copy()
        result["eob"] = result.emitter_id.map(memberships)
    if "counts" in jobs:
        result["membership_count"] = result.emitter_id.map(counts)
        result["shared_entry"] = result.membership_count.gt(1)
    if "repeat" in jobs:
        repeat = bench.samples(result.emitter_id.unique(), repeat=True).set_index("key")
        result[BOUNDS] = repeat.loc[result.emitter_id, BOUNDS].to_numpy()
    if "pairs" in jobs:
        pairs = bench.overlaps(repeat="repeat" in jobs)
        visible = set(result.emitter_id)
        partners = {key: [] for key in visible}
        for pair in pairs.itertuples():
            if pair.left_key in visible and pair.right_key in visible:
                partners[pair.left_key].append(pair.right_key)
                partners[pair.right_key].append(pair.left_key)
        result["bench_overlap_with"] = result.emitter_id.map(
            lambda key: ", ".join(partners[key])
        )
    if "echo" in jobs:
        result["simulated_review"] = result.emitter_id.map(counts).map(
            lambda n: "Check shared entry" if n > 1 else "Single list entry"
        )
    return result.reset_index(drop=True)


def download_bytes(prepared: pd.DataFrame) -> bytes:
    """The download is exactly the displayed dataframe as UTF-8 CSV in gzip."""
    return gzip.compress(
        prepared.to_csv(index=False, lineterminator="\n").encode("utf-8"), mtime=0
    )
