"""Persistent SQLite-backed mapping of short codes to URLs and hit counts."""

import secrets
import sqlite3
import string
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

# New codes are exactly 8 characters from ASCII letters and digits only.
_CODE_ALPHABET = string.ascii_letters + string.digits
_CODE_LENGTH = 8
_MAX_CODE_ATTEMPTS = 5
_BUSY_TIMEOUT_SECONDS = 5.0

_SCHEMA = """
CREATE TABLE IF NOT EXISTS urls (
    code TEXT PRIMARY KEY,
    url TEXT NOT NULL,
    hits INTEGER NOT NULL DEFAULT 0
)
"""


class StoreFull(Exception):
    """Raised when create() cannot proceed because the store is at capacity."""


def _generate_code() -> str:
    """Return a fresh 8-character code built from unbiased CSPRNG picks."""
    return "".join(secrets.choice(_CODE_ALPHABET) for _ in range(_CODE_LENGTH))


class Store:
    """A capacity-bounded, process-safe store of short codes.

    One instance owns one SQLite connection; separate Gunicorn workers each
    hold their own instance on the same file. Write transactions use
    BEGIN IMMEDIATE plus a bounded busy wait so concurrent workers serialize
    instead of losing increments or exceeding capacity.
    """

    def __init__(self, path: Path, *, capacity: int = 10_000) -> None:
        if capacity < 0:
            raise ValueError("capacity must be non-negative")
        self._capacity = capacity
        self._conn = sqlite3.connect(path, timeout=_BUSY_TIMEOUT_SECONDS)
        # Manual transaction control via BEGIN IMMEDIATE / COMMIT / ROLLBACK.
        self._conn.isolation_level = None
        # Stick with SQLite's default rollback journal. Switching journal_mode
        # needs an exclusive lock that concurrent processes opening the same
        # fresh database race for, and the conversion then fails instead of
        # waiting out the busy timeout; BEGIN IMMEDIATE below already
        # serializes writers across processes.
        try:
            self._conn.execute(_SCHEMA)
        except BaseException:
            self._conn.close()
            raise

    def create(self, url: str) -> str:
        """Store url verbatim and return a fresh 8-character code.

        Raises StoreFull if the store already holds capacity codes.
        """
        for _ in range(_MAX_CODE_ATTEMPTS):
            code = _generate_code()
            try:
                with self._transaction() as conn:
                    (count,) = conn.execute("SELECT COUNT(*) FROM urls").fetchone()
                    if count >= self._capacity:
                        raise StoreFull(f"store is at capacity ({self._capacity})")
                    conn.execute(
                        "INSERT INTO urls (code, url, hits) VALUES (?, ?, 0)",
                        (code, url),
                    )
                return code
            except sqlite3.IntegrityError as exc:
                # Random code collision: retry with a new code, never overwrite.
                if exc.sqlite_errorcode != sqlite3.SQLITE_CONSTRAINT_PRIMARYKEY:
                    raise
                continue
        raise RuntimeError(f"failed to allocate a unique code after {_MAX_CODE_ATTEMPTS} attempts")

    def redirect(self, code: str) -> str | None:
        """Increment the hit count and return the URL, or None if unknown."""
        with self._transaction() as conn:
            cursor = conn.execute("UPDATE urls SET hits = hits + 1 WHERE code = ?", (code,))
            if cursor.rowcount == 0:
                return None
            url: str = conn.execute("SELECT url FROM urls WHERE code = ?", (code,)).fetchone()[0]
            return url

    def lookup(self, code: str) -> str | None:
        """Return the URL without incrementing the hit count, or None."""
        row = self._conn.execute("SELECT url FROM urls WHERE code = ?", (code,)).fetchone()
        return None if row is None else str(row[0])

    def stats(self, code: str) -> int | None:
        """Return the hit count without incrementing it, or None if unknown."""
        row = self._conn.execute("SELECT hits FROM urls WHERE code = ?", (code,)).fetchone()
        return None if row is None else int(row[0])

    def close(self) -> None:
        self._conn.close()

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        conn = self._conn
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
            conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
