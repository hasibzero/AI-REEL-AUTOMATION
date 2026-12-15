"""Shared SQLite connection factory.

Every process (API, worker, scripts) hit the same SQLite file. The previous
code used ``with sqlite3.connect(...) as conn:`` everywhere, which commits on
exit but never closes the handle, so connections piled up and Windows file
locking surfaced as ``database is locked``.

``connect()`` returns a connection that

* uses WAL journalling plus a busy timeout, so readers never block the writer
  and concurrent writers wait instead of failing immediately, and
* closes itself when used as a context manager, keeping the original
  commit-on-success / rollback-on-error behaviour.
"""

from __future__ import annotations

import sqlite3

BUSY_TIMEOUT_MS = 15_000
DEFAULT_TIMEOUT_S = 30.0


class ManagedConnection(sqlite3.Connection):
    """Connection that closes itself at the end of a ``with`` block."""

    def __exit__(self, exc_type, exc, tb):
        try:
            return super().__exit__(exc_type, exc, tb)
        finally:
            self.close()


def connect(db_path: str, timeout: float = DEFAULT_TIMEOUT_S) -> ManagedConnection:
    conn = sqlite3.connect(
        db_path,
        timeout=timeout,
        factory=ManagedConnection,
        check_same_thread=False,
    )
    conn.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.row_factory = sqlite3.Row
    return conn
