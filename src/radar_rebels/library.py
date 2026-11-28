"""An offline bibliographic index of public historical system names."""

import hashlib
import json
import sqlite3
from collections import defaultdict
from collections.abc import Collection, Iterable
from contextlib import closing
from dataclasses import dataclass
from statistics import median

import pandas as pd

from radar_rebels.database import open_reference


def _load_scope():
    with open_reference() as db:
        code, accessed = db.execute("SELECT code, accessed FROM edition").fetchone()
        packs = db.execute(
            "SELECT pack_id, name, code FROM reading_lists ORDER BY position"
        ).fetchall()
        members = defaultdict(list)
        for pack, identifier in db.execute("""
            SELECT pack_id, system_id FROM list_entries JOIN systems USING (system_id)
            ORDER BY position
        """):
            members[pack].append(identifier)
    return (
        code,
        accessed,
        {pack: name for pack, name, _ in packs},
        {pack: code for pack, _, code in packs},
        {pack: tuple(members[pack]) for pack, _, _ in packs},
    )


SOURCE_EDITION, ACCESSED, PACKS, PACK_CODES, PACK_SYSTEMS = _load_scope()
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


def _selection(ids: Iterable[str], options: Collection[str]) -> list[str]:
    selected = {ids} if isinstance(ids, str) else set(ids)
    if not selected.issubset(options):
        raise ValueError("Unrecognized reference-library selection.")
    return [key for key in options if key in selected]


def _citations(system_ids: Iterable[str] | None) -> list[Citation]:
    with open_reference() as db:
        records = db.execute(
            """SELECT system_id, source_id, publisher, title, url, locator, annotation, labels_json
               FROM citations ORDER BY position"""
        ).fetchall()
    available = {row[0] for row in records}
    selected = available if system_ids is None else _selection(system_ids, available)
    return [
        Citation(*row[:-1], tuple(json.loads(row[-1])))
        for row in records
        if row[0] in selected
    ]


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
    if not selected:
        return pd.DataFrame(columns=_IDENTITY_COLUMNS)
    placeholders = ", ".join("?" for _ in selected)
    with open_reference() as db:
        systems = db.execute(
            f"""SELECT system_id, name, context FROM systems WHERE system_id IN
                (SELECT system_id FROM list_entries WHERE pack_id IN ({placeholders}))
                ORDER BY position""",
            selected,
        ).fetchall()
    citations = defaultdict(list)
    for item in _citations(row[0] for row in systems):
        citations[item.system_id].append(item)
    return pd.DataFrame(
        [
            (
                identifier,
                name,
                context,
                tuple(pack for pack in selected if identifier in PACK_SYSTEMS[pack]),
                tuple(label for item in citations[identifier] for label in item.labels),
                tuple(item.source_id for item in citations[identifier]),
            )
            for identifier, name, context in systems
        ],
        columns=_IDENTITY_COLUMNS,
    )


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
