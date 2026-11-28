"""An offline bibliographic index of public historical system names."""

import hashlib
import json
import sqlite3
from collections.abc import Iterable
from contextlib import closing
from dataclasses import dataclass
from statistics import median

import pandas as pd

ACCESSED = "2026-11-28"
SOURCE_EDITION = "RR-2026.11"
PACKS = {
    "NORTH": "North Sea",
    "RHINE": "Rhineland",
    "ELBE": "Elbe Valley",
    "ALPINE": "Alpine Foreland",
}
PACK_CODES = {
    "NORTH": "LIB-N01",
    "RHINE": "LIB-R02",
    "ELBE": "LIB-E03",
    "ALPINE": "LIB-A04",
}
# Regional reading groups are fictional. Membership selects publications for discussion.
PACK_SYSTEMS = {
    "NORTH": ("SA-6", "SA-8"),
    "RHINE": ("SA-8", "SA-12"),
    "ELBE": ("SA-6", "SA-12"),
    "ALPINE": ("SA-6", "SA-8", "SA-12"),
}
JOBS = {
    "aliases": "Consolidate alias index",
    "citations": "Flag citation coverage",
    "summary": "Summarize source labels",
    "echo": "EchoScribe · simulated AI",
}
JOB_DETAILS = {
    "aliases": "Keep one index entry per case-insensitive label within each system. Preserve every source spelling.",
    "citations": "Mark records that rely on a single publication in this edition.",
    "summary": "Calculate the median number of labels per cited publication for each record.",
    "echo": "Draft an editorial note using local rules. AI execution is simulated.",
}

_SYSTEMS = {
    "SA-6": (
        "2K12 Kub",
        "The Polish Aviation Museum traces the Soviet Kub to the early 1960s. In 2021, the Luftwaffe described using an SA-6 inherited from East Germany’s National People’s Army for training.",
    ),
    "SA-8": (
        "9K33 Osa",
        "A 2017 U.S. Air Force photo essay uses the names 9K33 Osa and SA-8 Gecko. A Smithsonian finding aid also lists Romb under the SA-8 heading.",
    ),
    "SA-12": (
        "S-300V",
        "A September 1997 agreement on confidence-building measures records SA-12 as the U.S. designation for the S-300V.",
    ),
}


@dataclass(frozen=True)
class Citation:
    system_id: str
    source_id: str
    publisher: str
    title: str
    url: str
    locator: str
    annotation: str
    labels: tuple[str, ...]


_CITATIONS = (
    Citation(
        "SA-6",
        "PL-MUSEUM",
        "Polish Aviation Museum",
        "Detection and guidance station SURN 1S91M1",
        "https://muzeumlotnictwa.pl/en/eksponaty/stacja-wykrywania-i-naprowadzania-surn-1s91m1-2/",
        "Collection entry, opening two paragraphs",
        "The museum identifies its exhibit as part of the 2K12 Kub and dates the family’s development to the early 1960s.",
        ("2K12 Kub", "SA-6", "Gainful"),
    ),
    Citation(
        "SA-6",
        "CZ-WHITEPAPER",
        "Czech Ministry of Defence",
        "Bílá kniha o obraně",
        "https://vlada.gov.cz/assets/ppov/brs/dokumenty/bila_kniha_o_obrane.pdf",
        "2011 edition, p. 157, entry for 2K12 KUB",
        "The ministry’s list of abbreviations uses the capitalized spelling KUB and gives the SA-6 name.",
        ("2K12 KUB", "SA-6", "Gainful"),
    ),
    Citation(
        "SA-6",
        "DE-LUFTWAFFE",
        "Bundeswehr · Luftwaffe",
        "Flugabwehrraketensystem SA-6",
        "https://www.bundeswehr.de/de/organisation/luftwaffe/aktuelles/ace21-sa-6-5090012",
        "31 May 2021, historical overview",
        "The Luftwaffe described the transfer of the SA-6 from the former East German armed forces and its subsequent use in training.",
        ("SA-6",),
    ),
    Citation(
        "SA-8",
        "USAF-PHOTO",
        "U.S. Air Force · 20th Fighter Wing Public Affairs",
        "An up-close look at the 20th FW mission",
        "https://www.shaw.af.mil/News/Article-Display/Article/1060804/an-up-close-look-at-the-20th-fw-mission/",
        "26 January 2017, photo captions",
        "Captions in the photo essay give both the Osa designation and the Gecko name.",
        ("9K33 Osa", "SA-8", "Gecko"),
    ),
    Citation(
        "SA-8",
        "US-NASM",
        "Smithsonian National Air and Space Museum",
        "National Air and Space Museum Technical Reference Files: Space History",
        "https://sirismm.si.edu/EADpdfs/NASM.XXXX.1183.O.pdf",
        "Series O, p. 375, archival heading OS-020560-01",
        "The finding aid lists Romb and Gecko as access terms under its SA-8 document folder.",
        ("SA-8", "Romb", "Gecko"),
    ),
    Citation(
        "SA-12",
        "US-STATE",
        "U.S. Department of State",
        "Agreement on Confidence-Building Measures Related to Systems to Counter Ballistic Missiles Other Than Strategic Ballistic Missiles",
        "https://1997-2001.state.gov/global/arms/factsheets/missdef/abm_cbm.html",
        "26 September 1997, General Provisions, section I.1",
        "The agreement identifies SA-12 as the American name for the system it calls S-300V.",
        ("S-300V", "SA-12"),
    ),
)

_IDENTITY_COLUMNS = [
    "system_id",
    "name",
    "context",
    "pack_ids",
    "aliases",
    "source_ids",
]
_SOURCE_COLUMNS = [
    "system_id",
    "source_id",
    "publisher",
    "title",
    "url",
    "accessed",
    "locator",
    "annotation",
]


def _selection(ids: Iterable[str], options: dict) -> list[str]:
    selected = {ids} if isinstance(ids, str) else set(ids)
    if not selected.issubset(options):
        raise ValueError("Unrecognized reference-library selection.")
    return [key for key in options if key in selected]


def _citations(system_ids: Iterable[str] | None) -> list[Citation]:
    selected = _SYSTEMS if system_ids is None else _selection(system_ids, _SYSTEMS)
    return [row for row in _CITATIONS if row.system_id in selected]


def sources(system_ids: Iterable[str] | None = None) -> pd.DataFrame:
    """Return bundled publication details, locators, and offline annotations."""
    return pd.DataFrame(
        [
            (
                row.system_id,
                row.source_id,
                row.publisher,
                row.title,
                row.url,
                ACCESSED,
                row.locator,
                row.annotation,
            )
            for row in _citations(system_ids)
        ],
        columns=_SOURCE_COLUMNS,
    )


def alias_citations(system_ids: Iterable[str] | None = None) -> pd.DataFrame:
    """Return the catalogue labels in each publication, including their original spelling."""
    return pd.DataFrame(
        [
            (row.system_id, label, row.source_id)
            for row in _citations(system_ids)
            for label in row.labels
        ],
        columns=["system_id", "alias", "source_id"],
    )


def query(pack_ids: Iterable[str]) -> pd.DataFrame:
    """Take the union of a selection of fictional reading lists."""
    selected = _selection(pack_ids, PACKS)
    rows = []
    for identifier, (name, context) in _SYSTEMS.items():
        memberships = tuple(
            pack for pack in selected if identifier in PACK_SYSTEMS[pack]
        )
        if memberships:
            citations = _citations(identifier)
            rows.append(
                (
                    identifier,
                    name,
                    context,
                    memberships,
                    tuple(label for citation in citations for label in citation.labels),
                    tuple(citation.source_id for citation in citations),
                )
            )
    return pd.DataFrame(rows, columns=_IDENTITY_COLUMNS)


def catalog() -> pd.DataFrame:
    return query(PACKS)


def _consolidate(labels: tuple[str, ...]) -> tuple[str, ...]:
    spellings = {}
    for label in labels:
        spellings.setdefault(label.casefold(), label)
    return tuple(spellings.values())


def prepare(records: pd.DataFrame, jobs: Iterable[str] = ()) -> pd.DataFrame:
    """Review names and publications without modifying the evidence rows."""
    selected = _selection(jobs, JOBS)
    result = records[_IDENTITY_COLUMNS].copy()
    if "aliases" in selected:
        result["aliases"] = result.aliases.map(_consolidate)
    result["citation_flag"] = ""
    if "citations" in selected:
        result["citation_flag"] = [
            "Single-source entry" if len(source_ids) == 1 else "Multiple sources"
            for source_ids in result.source_ids
        ]
    result["median_labels_per_source"] = pd.Series(
        pd.NA, index=result.index, dtype="Float64"
    )
    if "summary" in selected:
        result["median_labels_per_source"] = pd.array(
            [
                median(len(citation.labels) for citation in _citations(identifier))
                for identifier in result.system_id
            ],
            dtype="Float64",
        )
    result["review_note"] = ""
    if "echo" in selected:
        result["review_note"] = [
            "Seek a second publication to corroborate this index entry."
            if len(row.source_ids) == 1
            else f"Compare the spellings in the {len(row.source_ids)} cited publications."
            for row in result.itertuples()
        ]
    result.attrs["jobs"] = selected
    return result


_SCHEMA = """
PRAGMA page_size=4096;
PRAGMA foreign_keys=ON;
PRAGMA user_version=1;
CREATE TABLE systems(system_id TEXT PRIMARY KEY, name TEXT NOT NULL, context TEXT NOT NULL);
CREATE TABLE sources(source_id TEXT PRIMARY KEY, publisher TEXT NOT NULL, title TEXT NOT NULL,
                     url TEXT NOT NULL, accessed TEXT NOT NULL);
CREATE TABLE system_sources(system_id TEXT REFERENCES systems, source_id TEXT REFERENCES sources,
                            locator TEXT NOT NULL, annotation TEXT NOT NULL, PRIMARY KEY(system_id, source_id));
CREATE TABLE alias_evidence(system_id TEXT, source_id TEXT, alias TEXT NOT NULL, alias_key TEXT NOT NULL,
                            PRIMARY KEY(system_id, source_id, alias),
                            FOREIGN KEY(system_id, source_id) REFERENCES system_sources);
CREATE TABLE alias_index(system_id TEXT REFERENCES systems, position INTEGER, alias TEXT NOT NULL,
                         alias_key TEXT NOT NULL, PRIMARY KEY(system_id, position));
CREATE INDEX alias_lookup ON alias_index(alias_key, system_id);
CREATE INDEX alias_provenance ON alias_evidence(system_id, alias_key);
CREATE TABLE reading_lists(pack_id TEXT PRIMARY KEY, code TEXT NOT NULL UNIQUE, name TEXT NOT NULL);
CREATE TABLE list_entries(pack_id TEXT REFERENCES reading_lists, system_id TEXT REFERENCES systems,
                          PRIMARY KEY(pack_id, system_id));
CREATE TABLE review(system_id TEXT PRIMARY KEY REFERENCES systems, citation_flag TEXT,
                    median_labels_per_source REAL, review_note TEXT);
CREATE TABLE metadata(key TEXT PRIMARY KEY, value_json TEXT NOT NULL);
CREATE VIEW system_index AS
SELECT s.system_id, s.name, s.context,
       (SELECT group_concat(alias, ' · ') FROM
          (SELECT alias FROM alias_index WHERE system_id=s.system_id ORDER BY position)) AS aliases,
       (SELECT count(*) FROM system_sources WHERE system_id=s.system_id) AS source_count
FROM systems AS s;
"""


def _metadata(packs, jobs, prepared):
    selected_sources = sources(prepared.system_id)
    return {
        "format": "radar-rebels-public-reference",
        "version": 1,
        "source_edition": SOURCE_EDITION,
        "pack_ids": packs,
        "jobs": jobs,
        "system_count": len(prepared),
        "source_count": selected_sources.source_id.nunique(),
        "alias_count": sum(map(len, prepared.aliases)),
        "source_alias_count": len(alias_citations(prepared.system_id)),
    }


def _build(packs, jobs, prepared) -> tuple[bytes, dict]:
    metadata = _metadata(packs, jobs, prepared)
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript(_SCHEMA)
        db.executemany(
            "INSERT INTO reading_lists VALUES (?, ?, ?)",
            [(key, PACK_CODES[key], PACKS[key]) for key in packs],
        )
        for row in prepared.itertuples(index=False):
            db.execute(
                "INSERT INTO systems VALUES (?, ?, ?)",
                (row.system_id, row.name, row.context),
            )
            db.executemany(
                "INSERT INTO list_entries VALUES (?, ?)",
                [(key, row.system_id) for key in row.pack_ids],
            )
            db.executemany(
                "INSERT INTO alias_index VALUES (?, ?, ?, ?)",
                [
                    (row.system_id, position, label, label.casefold())
                    for position, label in enumerate(row.aliases, 1)
                ],
            )
            median_count = (
                None
                if pd.isna(row.median_labels_per_source)
                else float(row.median_labels_per_source)
            )
            db.execute(
                "INSERT INTO review VALUES (?, ?, ?, ?)",
                (
                    row.system_id,
                    row.citation_flag or None,
                    median_count,
                    row.review_note or None,
                ),
            )
        for citation in _citations(prepared.system_id):
            db.execute(
                "INSERT INTO sources VALUES (?, ?, ?, ?, ?)",
                (
                    citation.source_id,
                    citation.publisher,
                    citation.title,
                    citation.url,
                    ACCESSED,
                ),
            )
            db.execute(
                "INSERT INTO system_sources VALUES (?, ?, ?, ?)",
                (
                    citation.system_id,
                    citation.source_id,
                    citation.locator,
                    citation.annotation,
                ),
            )
            db.executemany(
                "INSERT INTO alias_evidence VALUES (?, ?, ?, ?)",
                [
                    (citation.system_id, citation.source_id, label, label.casefold())
                    for label in citation.labels
                ],
            )
        db.executemany(
            "INSERT INTO metadata VALUES (?, ?)",
            [
                (key, json.dumps(value, ensure_ascii=False))
                for key, value in metadata.items()
            ],
        )
        db.commit()
        return db.serialize(), metadata


def export_library(
    pack_ids: Iterable[str], jobs: Iterable[str], prepared: pd.DataFrame
) -> bytes:
    """Export a desktop SQLite library from a completed, reproducible review."""
    packs, selected = _selection(pack_ids, PACKS), _selection(jobs, JOBS)
    if not packs:
        raise ValueError("Select a reading list before exporting.")
    expected = prepare(query(packs), selected)
    if prepared.attrs.get("jobs") != selected or not set(expected).issubset(prepared):
        raise ValueError("Prepare the selected jobs before exporting.")
    actual = prepared[expected.columns].sort_values("system_id").reset_index(drop=True)
    if not actual.equals(expected.sort_values("system_id").reset_index(drop=True)):
        raise ValueError(
            "The prepared rows differ from the selected reference edition."
        )
    data, _ = _build(packs, selected, expected)
    return data


def verify_library(data: bytes, pack_ids: Iterable[str], jobs: Iterable[str]) -> dict:
    """Compare a generated edition with its local rebuild without opening supplied bytes."""
    packs, selected = _selection(pack_ids, PACKS), _selection(jobs, JOBS)
    if not packs:
        raise ValueError("Select a reading list before verifying.")
    expected, metadata = _build(packs, selected, prepare(query(packs), selected))
    if hashlib.sha256(data).digest() != hashlib.sha256(expected).digest():
        raise ValueError("The file differs from the selected local library build.")
    return metadata
