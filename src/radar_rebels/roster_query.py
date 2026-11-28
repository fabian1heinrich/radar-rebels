"""Run a single selection against an isolated snapshot of the current exercise."""

import sqlite3
from contextlib import closing
from time import monotonic

import pandas as pd


class RosterQueryError(ValueError):
    """An invalid query leaves the last successful roster available."""


def _permit(action, table, name, database, trigger):
    if action == sqlite3.SQLITE_SELECT:
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_READ and table == "emitters" and database == "main":
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_FUNCTION and name in {
        "like",
        "glob",
        "lower",
        "upper",
        "substr",
        "length",
        "trim",
        "count",
        "min",
        "max",
        "coalesce",
        "instr",
    }:
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def select_ids(statement: str, roster: pd.DataFrame) -> tuple[str, ...]:
    """Project validated emitter IDs from one local roster. SQL never opens its source file."""
    if not statement.strip():
        raise RosterQueryError("Enter a SELECT statement.")
    if len(statement.encode()) > 6000:
        raise RosterQueryError("Use a query shorter than 6,000 bytes.")
    allowed = set(roster.emitter_id)
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE emitters(emitter_id TEXT, label TEXT, eob_id TEXT)")
        db.executemany(
            "INSERT INTO emitters VALUES (?, ?, ?)",
            (
                (row.emitter_id, row.label, code)
                for row in roster.itertuples()
                for code in row.eob_ids
            ),
        )
        db.execute("PRAGMA query_only=ON")
        db.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED, 0)
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 32_000)
        db.setlimit(sqlite3.SQLITE_LIMIT_EXPR_DEPTH, 32)
        db.setlimit(sqlite3.SQLITE_LIMIT_COMPOUND_SELECT, 10)
        db.setlimit(sqlite3.SQLITE_LIMIT_COLUMN, 16)
        db.set_authorizer(_permit)
        deadline = monotonic() + 0.15
        db.set_progress_handler(lambda: int(monotonic() >= deadline), 1000)
        try:
            cursor = db.execute(statement)
            columns = [item[0].casefold() for item in cursor.description or ()]
            if columns.count("emitter_id") != 1:
                raise RosterQueryError(
                    "Return exactly one column named emitter_id. Other columns are optional."
                )
            index = columns.index("emitter_id")
            rows = cursor.fetchmany(257)
        except sqlite3.Error as exc:
            raise RosterQueryError(
                f"SQLite could not run this selection. {exc}"
            ) from None
    if len(rows) > 256:
        raise RosterQueryError("Use DISTINCT or return at most 256 rows.")
    ids = tuple(dict.fromkeys(row[index] for row in rows))
    if any(key not in allowed for key in ids):
        raise RosterQueryError(
            "Every returned emitter_id must exist in the current exercise."
        )
    return ids
