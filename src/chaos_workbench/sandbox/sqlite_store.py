"""Ephemeral seeded SQLite sandbox store implementing SandboxStorePort."""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Mapping, Sequence
from typing import Any

from chaos_workbench.core.contracts import compute_canonical_sha256

__all__ = ["EphemeralSqliteStore"]


def _validate_identifier(name: str) -> str:
    if not name or not all(ch.isalnum() or ch == "_" for ch in name):
        raise ValueError(f"Unsafe SQL identifier: {name!r}")
    return name


class EphemeralSqliteStore:
    """Thread-safe in-memory per-run SQLite database with deterministic canonical snapshots."""

    def __init__(
        self,
        *,
        ddl_by_table: Mapping[str, str],
        seeded_tables: Mapping[str, Sequence[Mapping[str, Any]]],
    ) -> None:
        self._lock = threading.Lock()
        self._table_names = tuple(sorted(ddl_by_table.keys()))
        self._conn = sqlite3.connect(":memory:", check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._closed = False

        with self._lock:
            cur = self._conn.cursor()
            for table_name in self._table_names:
                _validate_identifier(table_name)
                cur.execute(ddl_by_table[table_name])

            for table_name in self._table_names:
                rows = seeded_tables.get(table_name, ())
                for row in rows:
                    cols = [_validate_identifier(str(k)) for k in row.keys()]
                    placeholders = ", ".join("?" for _ in cols)
                    col_sql = ", ".join(cols)
                    values = [row[c] for c in cols]
                    cur.execute(
                        f"INSERT INTO {table_name} ({col_sql}) VALUES ({placeholders})",
                        values,
                    )
            self._conn.commit()

    @property
    def table_names(self) -> tuple[str, ...]:
        return self._table_names

    def query_rows(
        self,
        sql: str,
        params: Sequence[Any] = (),
    ) -> list[dict[str, Any]]:
        with self._lock:
            if self._closed:
                raise RuntimeError("EphemeralSqliteStore is closed")
            cur = self._conn.execute(sql, tuple(params))
            return [dict(row) for row in cur.fetchall()]

    def execute_write(
        self,
        sql: str,
        params: Sequence[Any] = (),
    ) -> int:
        with self._lock:
            if self._closed:
                raise RuntimeError("EphemeralSqliteStore is closed")
            cur = self._conn.execute(sql, tuple(params))
            self._conn.commit()
            return cur.rowcount

    def dump_all_tables(self) -> dict[str, list[dict[str, Any]]]:
        with self._lock:
            if self._closed:
                raise RuntimeError("EphemeralSqliteStore is closed")
            snapshot: dict[str, list[dict[str, Any]]] = {}
            for table_name in self._table_names:
                cur = self._conn.execute(f"SELECT * FROM {table_name} ORDER BY rowid ASC")
                snapshot[table_name] = [dict(row) for row in cur.fetchall()]
            return snapshot

    def snapshot_sha256(self) -> str:
        return compute_canonical_sha256(self.dump_all_tables())

    def close(self) -> None:
        with self._lock:
            if not self._closed:
                self._conn.close()
                self._closed = True
