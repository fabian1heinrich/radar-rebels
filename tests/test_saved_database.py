import sqlite3
from contextlib import closing

import pytest

from radar_rebels import bench, library
from radar_rebels.database import DATABASE, open_reference


def test_saved_database_rebuilds_from_seed_and_opens_read_only():
    with open_reference() as saved, closing(sqlite3.connect(":memory:")) as rebuilt:
        rebuilt.executescript(DATABASE.with_suffix(".sql").read_text(encoding="utf-8"))
        assert list(saved.iterdump()) == list(rebuilt.iterdump())
        assert saved.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert saved.execute("PRAGMA foreign_key_check").fetchall() == []
        assert saved.execute("PRAGMA user_version").fetchone() == (1,)
        assert (
            len(
                saved.execute(
                    "SELECT reference_id FROM measurement_references"
                ).fetchall()
            )
            == 3
        )
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            saved.execute("UPDATE bench_samples SET label = 'test' WHERE key = 'A'")


@pytest.mark.parametrize(
    ("repeat", "pairs"),
    [(False, [("A", "B"), ("B", "C"), ("C", "D")]), (True, [("A", "B")])],
)
def test_generator_runs_have_matching_intersection_annotations(repeat, pairs):
    samples = bench.samples(repeat=repeat).set_index("key")
    assert samples.label.to_dict() == {
        "A": "Copper",
        "B": "Cobalt",
        "C": "Jade",
        "D": "Violet",
        "E": "Quartz",
    }
    marked = bench.overlaps(repeat=repeat).set_index(["left_key", "right_key"])
    assert list(marked.index) == pairs
    for (left, right), annotation in marked.iterrows():
        pair = samples.loc[[left, right]]
        assert tuple(annotation) == (
            pair.rf_min_mhz.max(),
            pair.rf_max_mhz.min(),
            pair.width_min_us.max(),
            pair.width_max_us.min(),
        )
    assert samples.loc["E"].rf_min_mhz > samples.drop(index="E").rf_max_mhz.max()


def test_historical_export_and_teaching_chart_have_independent_data():
    packs = tuple(library.PACKS)
    edition = library.export_library(packs, (), library.prepare(library.query(packs)))
    with closing(sqlite3.connect(":memory:")) as db:
        db.deserialize(edition)
        tables = {name for (name,) in db.execute("SELECT name FROM sqlite_schema")}
        assert tables.isdisjoint(
            {"bench_samples", "bench_overlaps", "measurement_references"}
        )
        assert db.execute("SELECT count(*) FROM sources").fetchone() == (21,)
    with open_reference() as db:
        for table in ("bench_samples", "bench_overlaps", "measurement_references"):
            references = db.execute(f"PRAGMA foreign_key_list({table})").fetchall()
            assert all(foreign_key[2] == "bench_samples" for foreign_key in references)
