import json
import sqlite3
from contextlib import closing
from itertools import product

import pandas as pd
import pytest

from radar_rebels import library


def test_union_preserves_source_labels_and_selected_reading_list_memberships():
    raw = library.query(["NORTH", "RHINE", "NORTH"]).set_index("system_id")
    assert list(raw.index) == ["SA-6", "SA-8", "SA-12"]
    assert raw.loc["SA-8", "pack_ids"] == ("NORTH", "RHINE")
    assert raw.loc["SA-12", "pack_ids"] == ("RHINE",)
    assert raw.loc["SA-8", "name"] == "9K33 Osa"
    assert {"SA-6", "2K12 Kub", "2K12 KUB", "Gainful"} == set(
        raw.loc["SA-6", "aliases"]
    )
    full = library.sources(raw.index)
    assert len(full) == 7 and full.source_id.is_unique
    assert full.accessed.eq("2026-11-28").all()
    assert full.url.str.startswith("https://").all()
    assert full.annotation.str.len().gt(20).all()
    for identifier, row in raw.iterrows():
        evidence = library.alias_citations([identifier])
        assert tuple(evidence.alias) == row.aliases
        assert set(evidence.source_id) == set(row.source_ids)
    assert library.query([]).empty and library.sources([]).empty
    with pytest.raises(ValueError):
        library.query(["unknown"])


def test_job_effects_are_independent_and_source_spellings_remain_immutable():
    raw = library.catalog()
    initial = raw.copy(deep=True)
    baseline = library.prepare(raw)
    reviewed = library.prepare(raw, reversed(library.JOBS)).set_index("system_id")
    assert sum(map(len, baseline.aliases)) == 43
    assert sum(map(len, reviewed.aliases)) == 32
    assert set(reviewed.loc["SA-6", "aliases"]) == {"2K12 Kub", "SA-6", "Gainful"}
    assert reviewed.loc["SA-12", "citation_flag"] == "Single-source entry"
    assert reviewed.loc["SA-8", "citation_flag"] == "Multiple sources"
    assert reviewed.loc["SA-6", "median_labels_per_source"] == 3
    assert reviewed.loc["SA-12", "median_labels_per_source"] == 2
    assert reviewed.review_note.ne("").all()
    assert baseline.review_note.eq("").all()
    assert (
        baseline.median_labels_per_source.isna().all()
        and baseline.citation_flag.eq("").all()
    )
    pd.testing.assert_frame_equal(initial, raw)
    assert library.prepare(initial.iloc[:0], library.JOBS).empty


@pytest.mark.parametrize("flags", list(product([False, True], repeat=4)))
def test_sqlite_editions_are_deterministic_browsable_and_traceable(flags):
    packs = ["NORTH", "RHINE"]
    jobs = [key for key, enabled in zip(library.JOBS, flags, strict=True) if enabled]
    reviewed = library.prepare(library.query(packs), jobs)
    artifact = library.export_library(packs, jobs, reviewed)
    assert artifact.startswith(b"SQLite format 3\x00")
    assert artifact == library.export_library(
        reversed(packs), reversed(jobs), reviewed.iloc[::-1]
    )
    meta = library.verify_library(artifact, packs, jobs)
    with closing(sqlite3.connect(":memory:")) as db:
        db.deserialize(artifact)
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert db.execute("PRAGMA user_version").fetchone() == (1,)
        assert {
            k: json.loads(v) for k, v in db.execute("select * from metadata")
        } == meta
        assert db.execute("select count(*) from system_index").fetchone() == (3,)
        assert db.execute("select count(*) from sources").fetchone() == (
            meta["source_count"],
        )
        assert db.execute("select count(*) from alias_index").fetchone() == (
            meta["alias_count"],
        )
        assert db.execute("select count(*) from alias_evidence").fetchone() == (
            meta["source_alias_count"],
        )
        assert db.execute("select count(*) from list_entries").fetchone() == (4,)
        assert db.execute(
            "select distinct system_id from alias_index where alias_key=?", ("romb",)
        ).fetchall() == [("SA-8",)]
        # The prepared label still leads to both publishers and exact spellings.
        links = db.execute("""
            SELECT DISTINCT s.source_id, e.alias FROM alias_index i
            JOIN alias_evidence e USING(system_id, alias_key)
            JOIN sources s USING(source_id)
            WHERE i.system_id='SA-6' AND i.alias='2K12 Kub'
            ORDER BY s.source_id
        """).fetchall()
        assert links == [("CZ-WHITEPAPER", "2K12 KUB"), ("PL-MUSEUM", "2K12 Kub")]
        assert db.execute(
            "select count(*) from review where median_labels_per_source is not null"
        ).fetchone() == (3 if "summary" in jobs else 0,)
        assert db.execute(
            "select count(*) from review where review_note is not null"
        ).fetchone() == (3 if "echo" in jobs else 0,)


def test_library_rejects_stale_rows_jobs_or_bytes():
    raw = library.query(["NORTH"])
    prepared = library.prepare(raw, ["aliases"])
    artifact = library.export_library(["NORTH"], ["aliases"], prepared)
    with pytest.raises(ValueError):
        library.verify_library(artifact, ["RHINE"], ["aliases"])
    with pytest.raises(ValueError):
        library.verify_library(artifact[:-1], ["NORTH"], ["aliases"])
    with pytest.raises(ValueError):
        library.export_library(["NORTH"], ["echo"], prepared)
    with pytest.raises(ValueError):
        library.export_library(["RHINE"], ["aliases"], prepared)
    prepared.at[0, "name"] = "Unreviewed change"
    with pytest.raises(ValueError):
        library.export_library(["NORTH"], ["aliases"], prepared)
    with pytest.raises(ValueError):
        library.export_library([], [], library.prepare(library.query([])))
