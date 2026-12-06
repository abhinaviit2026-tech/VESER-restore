"""Persistent whole-disk filename index used by the existing VESPER file tools.

This module contains no command or assistant logic. ``vesper.py`` remains the
owner of voice parsing, file actions and responses; this is only its fast local
storage/indexing helper.
"""

from __future__ import annotations

import os
import re
import sqlite3
import threading
import time
from pathlib import Path
from typing import Iterable


class DiskIndex:
    """Index all accessible entries on local disks without reading file contents."""

    def __init__(
        self,
        database: Path,
        *,
        roots: Iterable[Path] | None = None,
        platform_name: str | None = None,
        stale_after: float = 6 * 60 * 60,
    ) -> None:
        self.database = Path(database)
        self._explicit_roots = [Path(root) for root in roots] if roots is not None else None
        self._platform = platform_name or os.name
        self.stale_after = float(stale_after)
        self._state_lock = threading.RLock()
        self._scanning = False
        self._last_error = ""
        self._visited = 0
        self._indexed = 0
        self._fts_available = False
        self.database.parent.mkdir(parents=True, exist_ok=True)
        self._prepare()

    @staticmethod
    def _key(value: str) -> str:
        value = (value or "").strip().lower()
        return re.sub(r"[^a-z0-9]+", " ", value).strip()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(str(self.database), timeout=10)
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA synchronous=NORMAL")
        connection.execute("PRAGMA temp_store=MEMORY")
        return connection

    def _prepare(self) -> None:
        with self._connect() as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS entries (
                    path TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    name_key TEXT NOT NULL,
                    parent TEXT NOT NULL,
                    is_dir INTEGER NOT NULL,
                    size INTEGER NOT NULL DEFAULT 0,
                    modified REAL NOT NULL DEFAULT 0,
                    scan_id INTEGER NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_entries_name_key ON entries(name_key);
                CREATE INDEX IF NOT EXISTS idx_entries_scan_id ON entries(scan_id);
                CREATE TABLE IF NOT EXISTS meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """
            )
            try:
                # External-content FTS stores only the filename terms + row ids;
                # full paths stay in the canonical entries table once.
                db.execute(
                    "CREATE VIRTUAL TABLE IF NOT EXISTS entries_fts USING "
                    "fts5(name_key, content='entries', content_rowid='rowid')"
                )
                self._fts_available = True
            except sqlite3.Error:
                self._fts_available = False

    def roots(self) -> list[Path]:
        if self._explicit_roots is not None:
            return [root for root in self._explicit_roots if root.exists()]
        roots: list[Path] = []
        if self._platform == "nt":
            try:
                import ctypes

                mask = ctypes.windll.kernel32.GetLogicalDrives()
                for index in range(26):
                    if not mask & (1 << index):
                        continue
                    value = f"{chr(65 + index)}:\\"
                    # 2=removable, 3=fixed. Network/optical media are deliberately
                    # excluded because they can disappear or block indefinitely.
                    if ctypes.windll.kernel32.GetDriveTypeW(value) in (2, 3):
                        roots.append(Path(value))
            except Exception:
                pass
        if not roots:
            anchor = Path.home().anchor or str(Path.home())
            roots.append(Path(anchor))
        return roots

    def _meta(self, key: str, default: str = "") -> str:
        try:
            with self._connect() as db:
                row = db.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
            return str(row[0]) if row else default
        except sqlite3.Error:
            return default

    def is_stale(self) -> bool:
        try:
            updated = float(self._meta("completed_at", "0"))
        except ValueError:
            updated = 0
        return not updated or time.time() - updated >= self.stale_after

    def refresh_async(self, *, force: bool = False) -> bool:
        with self._state_lock:
            if self._scanning or (not force and not self.is_stale()):
                return False
            self._scanning = True
        threading.Thread(
            target=self._refresh_worker,
            name="vesper-disk-index",
            daemon=True,
        ).start()
        return True

    def _refresh_worker(self) -> None:
        try:
            self.refresh()
        except Exception as exc:
            with self._state_lock:
                self._last_error = str(exc)
        finally:
            with self._state_lock:
                self._scanning = False

    def _walk(self, roots: list[Path]):
        stack = list(reversed(roots))
        database_files = {
            str(self.database).lower(),
            str(self.database.with_name(self.database.name + "-wal")).lower(),
            str(self.database.with_name(self.database.name + "-shm")).lower(),
        }
        while stack:
            directory = stack.pop()
            try:
                with os.scandir(directory) as iterator:
                    for entry in iterator:
                        try:
                            path = entry.path
                            if path.lower() in database_files:
                                continue
                            is_dir = entry.is_dir(follow_symlinks=False)
                            stat = entry.stat(follow_symlinks=False)
                            yield (
                                path,
                                entry.name,
                                self._key(entry.name),
                                str(Path(path).parent),
                                1 if is_dir else 0,
                                0 if is_dir else int(stat.st_size),
                                float(stat.st_mtime),
                            )
                            if is_dir and not entry.is_symlink():
                                stack.append(Path(path))
                        except (OSError, ValueError):
                            continue
            except (OSError, ValueError):
                continue

    def refresh(self) -> int:
        """Perform one complete accessible-disk pass while old results stay usable."""
        scan_id = time.time_ns()
        roots = self.roots()
        batch: list[tuple] = []
        indexed = 0
        with self._state_lock:
            self._scanning = True
            self._last_error = ""
            self._visited = 0
            self._indexed = 0
        try:
            with self._connect() as db:
                sql = (
                    "INSERT INTO entries(path,name,name_key,parent,is_dir,size,modified,scan_id) "
                    "VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(path) DO UPDATE SET "
                    "name=excluded.name,name_key=excluded.name_key,parent=excluded.parent,"
                    "is_dir=excluded.is_dir,size=excluded.size,modified=excluded.modified,"
                    "scan_id=excluded.scan_id"
                )
                for row in self._walk(roots):
                    batch.append((*row, scan_id))
                    indexed += 1
                    if len(batch) >= 2000:
                        db.executemany(sql, batch)
                        db.commit()
                        batch.clear()
                        with self._state_lock:
                            self._visited = indexed
                            self._indexed = indexed
                if batch:
                    db.executemany(sql, batch)
                    db.commit()
                # Entries not seen in this completed pass were deleted or belong
                # to a disk that is no longer mounted.
                db.execute("DELETE FROM entries WHERE scan_id <> ?", (scan_id,))
                if self._fts_available:
                    db.execute("INSERT INTO entries_fts(entries_fts) VALUES('rebuild')")
                completed = str(time.time())
                db.executemany(
                    "INSERT INTO meta(key,value) VALUES(?,?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (
                        ("completed_at", completed),
                        ("entry_count", str(indexed)),
                        ("roots", "|".join(str(root) for root in roots)),
                    ),
                )
                db.commit()
            with self._state_lock:
                self._visited = indexed
                self._indexed = indexed
            return indexed
        finally:
            with self._state_lock:
                self._scanning = False

    def search(self, query: str, *, limit: int = 20, files_only: bool = False) -> list[str]:
        key = self._key(query)
        if not key:
            return []
        limit = max(1, min(int(limit), 100))
        kind_sql = "AND is_dir = 0" if files_only else ""
        try:
            with self._connect() as db:
                # Exact lookup uses the ordinary B-tree and is typically <2 ms.
                rows = db.execute(
                    f"SELECT path FROM entries WHERE name_key = ? {kind_sql} "
                    "ORDER BY modified DESC LIMIT ?",
                    (key, limit),
                ).fetchall()
                if not rows and self._fts_available:
                    tokens = [token for token in key.split() if token]
                    expression = " ".join(f'"{token.replace(chr(34), chr(34) * 2)}"*' for token in tokens)
                    if expression:
                        extra = db.execute(
                            f"SELECT e.path FROM entries_fts "
                            f"JOIN entries e ON e.rowid = entries_fts.rowid "
                            f"WHERE entries_fts MATCH ? {kind_sql.replace('is_dir', 'e.is_dir')} "
                            "ORDER BY bm25(entries_fts), e.modified DESC LIMIT ?",
                            (expression, limit),
                        ).fetchall()
                        known = {str(row[0]).lower() for row in rows}
                        rows.extend(row for row in extra if str(row[0]).lower() not in known)
                        rows = rows[:limit]
                if len(rows) < limit and not self._fts_available:
                    # Compatibility fallback for Python/SQLite builds without
                    # FTS5. It is slower only for missing/non-prefix queries.
                    rows = db.execute(
                        f"SELECT path FROM entries WHERE name_key LIKE ? {kind_sql} "
                        "ORDER BY modified DESC LIMIT ?",
                        ("%" + key + "%", limit),
                    ).fetchall()
            return [str(row[0]) for row in rows]
        except sqlite3.Error:
            return []

    def rebuild_search_index(self) -> bool:
        """Rebuild only filename search terms; does not touch or rescan disks."""
        if not self._fts_available:
            return False
        try:
            with self._connect() as db:
                db.execute("INSERT INTO entries_fts(entries_fts) VALUES('rebuild')")
                db.commit()
            return True
        except sqlite3.Error:
            return False

    def status(self) -> dict:
        with self._state_lock:
            scanning = self._scanning
            visited = self._visited
            error = self._last_error
        try:
            count = int(self._meta("entry_count", "0"))
        except ValueError:
            count = 0
        return {
            "scanning": scanning,
            "visited": visited,
            "indexed": count,
            "completed_at": self._meta("completed_at", ""),
            "roots": [value for value in self._meta("roots", "").split("|") if value],
            "error": error,
        }
