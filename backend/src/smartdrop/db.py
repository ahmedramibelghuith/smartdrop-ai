"""SQLite storage for history, learned decisions and cached vectors."""

import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS analyses (
    id TEXT PRIMARY KEY,
    path TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    query TEXT NOT NULL,
    result TEXT NOT NULL,
    created REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS analyses_fingerprint ON analyses (fingerprint, created);

-- A row is written as 'pending' before the file moves, so a crash is detectable.
CREATE TABLE IF NOT EXISTS operations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch TEXT NOT NULL,
    analysis_id TEXT,
    source TEXT NOT NULL,
    old_path TEXT NOT NULL,
    new_path TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'done', 'undone', 'failed')),
    created REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS operations_batch ON operations (batch);

CREATE TABLE IF NOT EXISTS decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    operation_id INTEGER REFERENCES operations (id),
    query TEXT NOT NULL,
    suggested_name TEXT NOT NULL,
    final_name TEXT NOT NULL,
    final_dir TEXT NOT NULL,
    kept_in_place INTEGER NOT NULL,
    created REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS vectors (
    backend TEXT NOT NULL,
    digest TEXT NOT NULL,
    vector BLOB NOT NULL,
    PRIMARY KEY (backend, digest)
);
"""


class Database:
    """One connection shared between threads, with every use serialised by a lock."""

    def __init__(self, path: Path | str):
        self._lock = threading.RLock()
        self._connection = sqlite3.connect(path, check_same_thread=False)
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA journal_mode = WAL")
        self._connection.executescript(SCHEMA)

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock, self._connection:
            yield self._connection

    def rows(self, sql: str, parameters: tuple = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._connection.execute(sql, parameters).fetchall()

    def close(self) -> None:
        with self._lock:
            self._connection.close()
