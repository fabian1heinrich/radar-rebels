"""Read-only access to the catalogue shipped in the application package."""

import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path

DATABASE = Path(__file__).resolve().parent / "assets" / "reference.sqlite"


@contextmanager
def open_reference() -> Iterator[sqlite3.Connection]:
    uri = f"{DATABASE.as_uri()}?mode=ro&immutable=1"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        yield db
