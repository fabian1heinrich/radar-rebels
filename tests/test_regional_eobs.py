import sqlite3
from contextlib import closing

import pytest

from radar_rebels import regional_eobs
from radar_rebels.database import DATABASE


@pytest.mark.parametrize(
    ("area", "prefix"),
    [("germany", "DE"), ("kaliningrad", "KG"), ("romania", "RO"), ("baltics", "BA")],
)
def test_combine_and_filter_exercise_eobs(area, prefix):
    first, second = f"{prefix}-A", f"{prefix}-B"
    eobs = regional_eobs.eobs(area)
    assert list(eobs.eob_id) == [first, second]
    assert list(eobs.emitter_count) == [4, 4]
    single = regional_eobs.emitters(area, second)
    assert list(single.slot) == [3, 4, 5, 6]
    assert all(ids == (second,) for ids in single.eob_ids)

    combined = regional_eobs.emitters(area, [second, first, first])
    assert combined.emitter_id.is_unique
    assert list(combined.slot) == [1, 2, 3, 4, 5, 6]
    assert list(combined.eob_ids) == [
        (first,),
        (first,),
        (first, second),
        (first, second),
        (second,),
        (second,),
    ]
    assert list(combined.set_index("slot").loc[single.slot].emitter_id) == list(
        single.emitter_id
    )


def test_unknown_or_out_of_area_ids_leave_a_stable_empty_roster():
    assert regional_eobs.regions().region_id.tolist() == [
        "germany",
        "kaliningrad",
        "romania",
        "baltics",
    ]
    expected_columns = ["emitter_id", "label", "slot", "eob_ids"]
    for area, selection in (
        ("baltics", []),
        ("romania", ["KG-A", "invalid"]),
        ("missing", ["DE-A"]),
    ):
        markers = regional_eobs.emitters(area, selection)
        assert markers.empty and list(markers) == expected_columns


def test_database_rejects_cross_region_memberships():
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript(DATABASE.with_suffix(".sql").read_text(encoding="utf-8"))
        with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
            db.execute(
                "INSERT INTO exercise_memberships VALUES (?, ?, ?)",
                ("romania", "RO-A", "KG-01"),
            )
