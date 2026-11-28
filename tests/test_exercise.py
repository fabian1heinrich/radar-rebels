import hashlib
import io
import json
from itertools import product
from zipfile import ZipFile

import pandas as pd
import pytest

from radar_rebels import exercise as ex


def test_pack_memberships_are_a_deduplicated_union_of_curated_cards():
    all_cards = ex.catalog()
    assert all_cards.card_id.is_unique
    assert set(all_cards.card_id) == {
        card for cards in ex.PACK_CARDS.values() for card in cards
    }
    assert set(ex.PACK_CODES) == set(ex.PACKS) == set(ex.PACK_CARDS)
    assert all(
        3 <= len(set(cards)) == len(cards) <= 5 for cards in ex.PACK_CARDS.values()
    )
    assert all_cards.page_start.le(all_cards.verified_page_start).all()
    assert all_cards.verified_page_end.le(all_cards.page_end).all()
    selected = ex.query(["RHINE", "NORTH", "NORTH"])
    pd.testing.assert_frame_equal(selected, ex.query(["NORTH", "RHINE"]))
    assert len(selected) == 7
    assert selected.set_index("card_id").loc["EW-101", "pack_ids"] == "NORTH, RHINE"
    assert ex.query(["RHINE"]).set_index("card_id").loc["EW-101", "pack_ids"] == "RHINE"
    assert ex.query([]).empty
    with pytest.raises(ValueError):
        ex.query(["UNKNOWN"])


def test_job_dependencies_and_review_notes_follow_the_prepared_citations():
    cards = ex.query(["NORTH", "RHINE"])
    initial = cards.copy(deep=True)
    baseline = ex.prepare(cards)
    verified = ex.prepare(cards, reversed(ex.JOBS))
    assert baseline.overlap_with.eq("").all()
    assert baseline.median_rating.isna().all()
    assert baseline.review_note.eq("").all()
    assert set(ex.overlap_pairs(verified)) < set(ex.overlap_pairs(cards))
    assert len(ex.overlap_pairs(cards)) == 14
    assert len(ex.overlap_pairs(verified)) == 3
    assert verified.review_note.ne("").all()
    for card in verified.itertuples(index=False):
        peers = [
            b if card.card_id == a else a
            for a, b in ex.overlap_pairs(verified)
            if card.card_id in (a, b)
        ]
        assert list(filter(None, card.overlap_with.split(", "))) == peers
        assert (
            card.median_rating
            == sorted((card.rating_1, card.rating_2, card.rating_3))[1]
        )
    pd.testing.assert_frame_equal(cards, initial)
    only_notes = ex.prepare(cards, ["echo"])
    pd.testing.assert_series_equal(only_notes.page_start, initial.page_start)
    assert only_notes.median_rating.isna().all()
    assert only_notes.overlap_with.eq("").all()
    assert only_notes.review_note.ne("").all()


def test_single_shared_page_and_edition_count_as_intersections():
    cards = pd.DataFrame(
        [
            ("a", 10, 12, 1, 2),
            ("b", 12, 15, 2, 3),
            ("c", 12, 15, 4, 4),
        ],
        columns=["card_id", "page_start", "page_end", "edition_start", "edition_end"],
    )
    assert ex.overlap_pairs(cards) == [("a", "b")]


@pytest.mark.parametrize("enabled", list(product([False, True], repeat=4)))
def test_every_job_combination_exports_a_verified_desktop_review(enabled):
    jobs = [key for key, on in zip(ex.JOBS, enabled, strict=True) if on]
    packs = ["NORTH", "RHINE"]
    source = ex.query(packs)
    result = ex.prepare(source, jobs)
    data = ex.export_debrief(packs, jobs, result)
    assert data == ex.export_debrief(reversed(packs), reversed(jobs), result.iloc[::-1])
    with ZipFile(io.BytesIO(data)) as archive:
        assert archive.namelist() == ["manifest.json", "review.csv"]
        review_digest = hashlib.sha256(archive.read("review.csv")).hexdigest()
    manifest, review = ex.read_debrief(data)
    assert manifest["review_sha256"] == review_digest
    assert manifest["source"]["handbook"] == ex.HANDBOOK
    assert manifest["exercise_codes"] == [ex.PACK_CODES[pack] for pack in packs]
    assert manifest["jobs"] == jobs
    assert manifest["stats"] == {
        "pack_memberships": 8,
        "unique_cards": 7,
        "duplicate_memberships": 1,
        "editorial_ratings": 21,
        "source_overlap_pairs": 14,
        "prepared_overlap_pairs": len(ex.overlap_pairs(result)),
    }
    pd.testing.assert_frame_equal(review, result[review.columns], check_dtype=False)


def test_export_rejects_a_stale_or_edited_run():
    source = ex.query(["ELBE"])
    prepared = ex.prepare(source, ["flag"])
    with pytest.raises(ValueError):
        ex.export_debrief(["ELBE"], ["flag", "index"], prepared)
    with pytest.raises(ValueError):
        ex.export_debrief(["NORTH"], ["flag"], prepared)
    prepared.loc[0, "page_start"] += 1
    with pytest.raises(ValueError):
        ex.export_debrief(["ELBE"], ["flag"], prepared)
    with pytest.raises(ValueError):
        ex.export_debrief([], [], ex.prepare(ex.query([])))


@pytest.mark.parametrize(
    "tamper", ["checksum", "csv", "stats", "version", "members", "type"]
)
def test_reader_rejects_unverifiable_archives(tamper):
    archive = ex.export_debrief(["NORTH"], [], ex.prepare(ex.query(["NORTH"])))
    with ZipFile(io.BytesIO(archive)) as original:
        manifest = json.loads(original.read("manifest.json"))
        review = original.read("review.csv")
    if tamper == "checksum":
        manifest["review_sha256"] = ""
    elif tamper == "csv":
        review = review.replace(b"Emitter index", b"Changed entry")
        manifest["review_sha256"] = hashlib.sha256(review).hexdigest()
    elif tamper == "stats":
        manifest["stats"]["source_overlap_pairs"] = 999
    elif tamper == "version":
        manifest["version"] = 72
    elif tamper == "type":
        manifest["pack_ids"] = "NORTH"

    buffer = io.BytesIO()
    with ZipFile(buffer, "w") as altered:
        altered.writestr("manifest.json", json.dumps(manifest))
        altered.writestr("review.csv", review)
        if tamper == "members":
            altered.writestr("unexpected.txt", "extra")
    with pytest.raises(ValueError):
        ex.read_debrief(buffer.getvalue())


def test_unknown_job_ids_and_invalid_zip_have_clear_errors():
    with pytest.raises(ValueError, match="Unrecognized"):
        ex.prepare(ex.catalog(), ["missing"])
    with pytest.raises(ValueError, match="Unreadable"):
        ex.read_debrief(b"")
