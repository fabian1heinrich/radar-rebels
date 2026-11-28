"""Desk exercises for reviewing citations in a fictional EW classroom handbook."""

import hashlib
import io
import json
import zlib
from collections.abc import Iterable
from itertools import combinations
from zipfile import BadZipFile, ZipFile, ZipInfo

import pandas as pd

HANDBOOK = "EW Classroom Handbook"
CATALOGUE_VERSION = "RR-HBK-01"
PACKS = {
    "NORTH": "North Sea",
    "RHINE": "Rhineland",
    "ELBE": "Elbe Valley",
    "ALPINE": "Alpine Foreland",
}
PACK_CODES = {
    "NORTH": "EOB-N01",
    "RHINE": "EOB-R02",
    "ELBE": "EOB-E03",
    "ALPINE": "EOB-A04",
}
PACK_CARDS = {
    "NORTH": ("EW-101", "EW-102", "EW-103", "EW-104"),
    "RHINE": ("EW-101", "EW-105", "EW-106", "EW-107"),
    "ELBE": ("EW-103", "EW-108", "EW-109", "EW-110"),
    "ALPINE": ("EW-104", "EW-107", "EW-111", "EW-112"),
}
JOBS = {
    "index": "Verify page citations",
    "flag": "Flag ambiguous references",
    "median": "Summarize editorial ratings",
    "echo": "EchoScribe · simulated AI",
}
JOB_DETAILS = {
    "index": "Replace draft page ranges with the exact citations in the handbook index.",
    "flag": "Flag cards that cite at least one identical page in the same handbook edition.",
    "median": "Find the median of three editors’ clarity ratings on a 1–5 scale.",
    "echo": "Draft a review note from a local set of editorial rules. AI execution is simulated.",
}

# One handbook across six fictional editions. The integer page numbers and
# edition numbers are inclusive. The final three integers are clarity ratings.
_CARD_COLUMNS = [
    "card_id",
    "title",
    "category",
    "learning_prompt",
    "page_start",
    "page_end",
    "edition_start",
    "edition_end",
    "verified_page_start",
    "verified_page_end",
    "rating_1",
    "rating_2",
    "rating_3",
]
_CARDS = (
    (
        "EW-101",
        "Emitter index",
        "Vocabulary",
        "Locate the approved spelling of the emitter heading.",
        8,
        22,
        1,
        4,
        10,
        12,
        4,
        2,
        4,
    ),
    (
        "EW-102",
        "Receiver glossary",
        "Vocabulary",
        "Check which editions carry the glossary headword.",
        12,
        26,
        2,
        4,
        17,
        20,
        3,
        4,
        4,
    ),
    (
        "EW-103",
        "Spectrum vocabulary",
        "Vocabulary",
        "Trace a classroom term to its cited glossary page.",
        17,
        32,
        1,
        3,
        20,
        22,
        2,
        4,
        2,
    ),
    (
        "EW-104",
        "EOB revision sheet",
        "Recordkeeping",
        "Identify the page that explains electronic order of battle revision labels.",
        30,
        46,
        3,
        5,
        38,
        40,
        4,
        5,
        4,
    ),
    (
        "EW-105",
        "Source citation key",
        "References",
        "Locate the example that expands abbreviated handbook citations.",
        6,
        18,
        2,
        3,
        12,
        14,
        3,
        3,
        5,
    ),
    (
        "EW-106",
        "Catalogue cross-reference",
        "References",
        "Find the cross-reference for a renamed catalogue heading.",
        17,
        36,
        3,
        5,
        26,
        29,
        4,
        3,
        5,
    ),
    (
        "EW-107",
        "Terminology errata",
        "Change history",
        "Review how a spelling correction is recorded across editions.",
        29,
        47,
        4,
        6,
        39,
        42,
        3,
        1,
        2,
    ),
    (
        "EW-108",
        "Edition concordance",
        "Change history",
        "Check the index that relates old and new section headings.",
        18,
        34,
        3,
        6,
        23,
        27,
        3,
        4,
        3,
    ),
    (
        "EW-109",
        "Index notation",
        "References",
        "Distinguish preferred terms from see-also entries in the index.",
        4,
        20,
        1,
        2,
        8,
        12,
        5,
        4,
        4,
    ),
    (
        "EW-110",
        "Archive accession log",
        "Recordkeeping",
        "Review the example showing how an edition receives an archive entry.",
        36,
        52,
        3,
        6,
        44,
        48,
        3,
        5,
        4,
    ),
    (
        "EW-111",
        "Margin note register",
        "Recordkeeping",
        "Follow a classroom annotation into the editorial register.",
        32,
        48,
        2,
        5,
        34,
        37,
        2,
        2,
        4,
    ),
    (
        "EW-112",
        "Source attribution rubric",
        "References",
        "Find the checklist used to credit a handbook contributor.",
        35,
        51,
        3,
        6,
        42,
        44,
        4,
        3,
        5,
    ),
)
_REVIEW_COLUMNS = [
    "card_id",
    "title",
    "category",
    "pack_ids",
    "page_start",
    "page_end",
    "edition_start",
    "edition_end",
    "overlap_with",
    "median_rating",
    "review_note",
]


def _ordered(ids: Iterable[str], options: dict[str, str]) -> list[str]:
    selected = {ids} if isinstance(ids, str) else set(ids)
    if not selected.issubset(options):
        raise ValueError("Unrecognized classroom catalogue selection.")
    return [key for key in options if key in selected]


def catalog() -> pd.DataFrame:
    """Return an independent copy of all classroom cards and their draft citations."""
    return query(PACKS)


def query(pack_ids: Iterable[str]) -> pd.DataFrame:
    """Read each selected card once and record the selected packs that reference it."""
    keys = _ordered(pack_ids, PACKS)
    selected_cards = {card for key in keys for card in PACK_CARDS[key]}
    cards = pd.DataFrame(_CARDS, columns=_CARD_COLUMNS)
    result = cards[cards.card_id.isin(selected_cards)].reset_index(drop=True)
    result["pack_ids"] = [
        ", ".join(key for key in keys if card in PACK_CARDS[key])
        for card in result.card_id
    ]
    return result


def overlap_pairs(records: pd.DataFrame) -> list[tuple[str, str]]:
    """List card pairs sharing a cited page in at least one common handbook edition."""
    pairs = []
    for a, b in combinations(records.sort_values("card_id").itertuples(index=False), 2):
        same_page = max(a.page_start, b.page_start) <= min(a.page_end, b.page_end)
        same_edition = max(a.edition_start, b.edition_start) <= min(
            a.edition_end, b.edition_end
        )
        if same_page and same_edition:
            pairs.append((a.card_id, b.card_id))
    return pairs


def _editorial_note(row) -> str:
    if row.overlap_with:
        return f"Check the shared citation with {row.overlap_with}."
    if row.page_end - row.page_start >= 10:
        return "Check the broad page citation against the handbook index."
    if pd.notna(row.median_rating) and row.median_rating <= 2:
        return "Ask an editor to clarify the wording of this card."
    return "Confirm the cited heading during the next editorial reading."


def prepare(records: pd.DataFrame, jobs: Iterable[str] = ()) -> pd.DataFrame:
    """Run the selected editorial jobs in canonical order, keeping source cards intact."""
    selected = _ordered(jobs, JOBS)
    result = records[[*_CARD_COLUMNS, "pack_ids"]].copy(deep=True)
    if "index" in selected:
        result["page_start"] = result.verified_page_start
        result["page_end"] = result.verified_page_end

    result["overlap_with"] = ""
    if "flag" in selected:
        peers = {card: [] for card in result.card_id}
        for a, b in overlap_pairs(result):
            peers[a].append(b)
            peers[b].append(a)
        result["overlap_with"] = [", ".join(peers[card]) for card in result.card_id]

    result["median_rating"] = pd.Series(pd.NA, index=result.index, dtype="Int64")
    if "median" in selected:
        result["median_rating"] = (
            result[["rating_1", "rating_2", "rating_3"]].median(axis=1).astype("Int64")
        )

    result["review_note"] = ""
    if "echo" in selected:
        result["review_note"] = [
            _editorial_note(row) for row in result.itertuples(index=False)
        ]
    result.attrs["jobs"] = selected
    return result


def _debrief_parts(packs, jobs, source, prepared):
    review = prepared[_REVIEW_COLUMNS].sort_values("card_id")
    csv = review.to_csv(index=False, lineterminator="\n").encode("utf-8")
    membership_count = sum(len(PACK_CARDS[pack]) for pack in packs)
    manifest = {
        "format": "radar-rebels-classroom-debrief",
        "version": 1,
        "source": {
            "id": CATALOGUE_VERSION,
            "handbook": HANDBOOK,
            "description": "Fictional classroom teaching cards and simulated editorial ratings.",
            "editions": 6,
        },
        "pack_ids": packs,
        "exercise_codes": [PACK_CODES[pack] for pack in packs],
        "jobs": jobs,
        "job_methods": {job: JOB_DETAILS[job] for job in jobs},
        "stats": {
            "pack_memberships": membership_count,
            "unique_cards": len(source),
            "duplicate_memberships": membership_count - len(source),
            "editorial_ratings": len(source) * 3,
            "source_overlap_pairs": len(overlap_pairs(source)),
            "prepared_overlap_pairs": len(overlap_pairs(prepared)),
        },
        "review_sha256": hashlib.sha256(csv).hexdigest(),
    }
    return manifest, csv


def export_debrief(
    pack_ids: Iterable[str], jobs: Iterable[str], prepared: pd.DataFrame
) -> bytes:
    """Build a stable desktop ZIP after checking the prepared rows against the catalogue."""
    packs, selected_jobs = _ordered(pack_ids, PACKS), _ordered(jobs, JOBS)
    if not packs:
        raise ValueError("Select an exercise pack before exporting a debrief.")
    source = query(packs)
    expected = (
        prepare(source, selected_jobs).sort_values("card_id").reset_index(drop=True)
    )
    if prepared.attrs.get("jobs") != selected_jobs or not set(
        expected.columns
    ).issubset(prepared.columns):
        raise ValueError("Prepare the selected classroom jobs before exporting.")
    actual = prepared[expected.columns].sort_values("card_id").reset_index(drop=True)
    if not expected.equals(actual):
        raise ValueError(
            "The prepared classroom records differ from the selected catalogue run."
        )
    manifest, csv = _debrief_parts(packs, selected_jobs, source, expected)
    output = io.BytesIO()
    with ZipFile(output, "w") as archive:
        for name, data in [
            (
                "manifest.json",
                (
                    json.dumps(manifest, sort_keys=True, indent=2, ensure_ascii=False)
                    + "\n"
                ).encode("utf-8"),
            ),
            ("review.csv", csv),
        ]:
            # Fixed ZIP metadata keeps equal selections byte-identical across machines.
            entry = ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, data)
    return output.getvalue()


def read_debrief(data: bytes) -> tuple[dict, pd.DataFrame]:
    """Verify the archive against its checksum and replay of the bundled desk exercise."""
    if len(data) > 256_000:
        raise ValueError("The classroom archive exceeds the supported size.")
    try:
        with ZipFile(io.BytesIO(data)) as archive:
            members = archive.infolist()
            if sorted(m.filename for m in members) != [
                "manifest.json",
                "review.csv",
            ] or any(m.file_size > 128_000 for m in members):
                raise ValueError("Unexpected classroom archive contents.")
            manifest = json.loads(archive.read("manifest.json"))
            review = archive.read("review.csv")
        if (
            not isinstance(manifest, dict)
            or manifest.get("format") != "radar-rebels-classroom-debrief"
            or manifest.get("version") != 1
        ):
            raise ValueError("Unrecognized classroom debrief version.")
        if hashlib.sha256(review).hexdigest() != manifest.get("review_sha256"):
            raise ValueError("The classroom review checksum does not match.")
        if not isinstance(manifest.get("pack_ids"), list) or not isinstance(
            manifest.get("jobs"), list
        ):
            raise TypeError("Invalid exercise pack or job list.")
        packs, jobs = (
            _ordered(manifest["pack_ids"], PACKS),
            _ordered(manifest["jobs"], JOBS),
        )
        if not packs:
            raise ValueError("The debrief does not contain any exercise pack.")
        source = query(packs)
        prepared = prepare(source, jobs)
        expected_manifest, expected_review = _debrief_parts(
            packs, jobs, source, prepared
        )
        if manifest != expected_manifest or review != expected_review:
            raise ValueError(
                "This debrief differs from the selected classroom catalogue run."
            )
    except (
        BadZipFile,
        EOFError,
        OSError,
        RuntimeError,
        TypeError,
        UnicodeDecodeError,
        json.JSONDecodeError,
        zlib.error,
    ) as exc:
        raise ValueError("Unreadable classroom debrief archive.") from exc
    frame = pd.read_csv(
        io.BytesIO(review),
        keep_default_na=False,
        na_values={"median_rating": [""]},
        dtype={"median_rating": "Int64"},
    )
    return manifest, frame
