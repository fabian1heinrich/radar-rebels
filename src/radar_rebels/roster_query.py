"""Run a single selection against an isolated snapshot of the current EOB scope."""

import sqlite3
from contextlib import closing
from time import monotonic

import pandas as pd

TABLES = {"emitters", "modes"}
EMITTER_COLUMNS = ["emitter_id", "label", "designator", "function"]
MODE_COLUMNS = [
    "mode_id",
    "emitter_id",
    "designator",
    "mode",
    "rf_min_mhz",
    "rf_max_mhz",
    "pw_min_us",
    "pw_max_us",
    "pri_min_us",
    "pri_max_us",
]


class RosterQueryError(ValueError):
    """An invalid query leaves the last successful result available."""


def _permit(action, table, name, database, trigger):
    if action == sqlite3.SQLITE_SELECT:
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_READ and table in TABLES and database == "main":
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
        "abs",
        "round",
        "avg",
        "sum",
    }:
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def select_ids(
    statement: str, emitters: pd.DataFrame, modes: pd.DataFrame
) -> tuple[str, ...]:
    """Project validated emitter IDs from in-memory copies of the scoped tables.

    ``emitters`` is ``emitter_db.emitters(eobs)`` (one sandbox row per emitter and EOB
    membership); ``modes`` is ``emitter_db.query_modes(eobs)``. SQL never opens the
    database file.
    """
    if not statement.strip():
        raise RosterQueryError("Enter a SELECT statement.")
    if len(statement.encode()) > 6000:
        raise RosterQueryError("Use a query shorter than 6,000 bytes.")
    allowed = set(emitters.emitter_id)
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute(
            "CREATE TABLE emitters(emitter_id TEXT, label TEXT, designator TEXT, "
            "function TEXT, eob_id TEXT)"
        )
        db.executemany(
            "INSERT INTO emitters VALUES (?, ?, ?, ?, ?)",
            (
                (row.emitter_id, row.label, row.designator, row.function, code)
                for row in emitters.itertuples()
                for code in row.eob_ids
            ),
        )
        db.execute(
            "CREATE TABLE modes(mode_id TEXT, emitter_id TEXT, designator TEXT, mode TEXT, "
            "rf_min_mhz REAL, rf_max_mhz REAL, pw_min_us REAL, pw_max_us REAL, "
            "pri_min_us REAL, pri_max_us REAL)"
        )
        db.executemany(
            f"INSERT INTO modes VALUES ({', '.join('?' * len(MODE_COLUMNS))})",
            modes[MODE_COLUMNS].astype(object).itertuples(index=False, name=None),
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
            "Every returned emitter_id must exist in the selected EOBs."
        )
    return ids
