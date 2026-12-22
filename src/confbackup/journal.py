"""Журнал копий и событий в SQLite (слой данных)."""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from .errors import BackupNotFoundError
from .models import BackupRecord, Event, FileRecord

SCHEMA = """
CREATE TABLE IF NOT EXISTS backups (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    created_at TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('ok', 'partial', 'failed')),
    archive_path TEXT,
    size_bytes INTEGER NOT NULL DEFAULT 0,
    sha256 TEXT,
    files_count INTEGER NOT NULL DEFAULT 0,
    errors_count INTEGER NOT NULL DEFAULT 0,
    warnings_count INTEGER NOT NULL DEFAULT 0,
    duration_ms INTEGER NOT NULL DEFAULT 0,
    verify_status TEXT CHECK (verify_status IN ('ok', 'corrupted', 'missing')),
    verified_at TEXT,
    deleted_at TEXT
);
CREATE INDEX IF NOT EXISTS backups_source ON backups (source, created_at);

CREATE TABLE IF NOT EXISTS backup_files (
    id INTEGER PRIMARY KEY,
    backup_id INTEGER NOT NULL REFERENCES backups (id) ON DELETE CASCADE,
    path TEXT NOT NULL,
    size INTEGER NOT NULL,
    sha256 TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS backup_files_backup ON backup_files (backup_id);

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    level TEXT NOT NULL CHECK (level IN ('INFO', 'WARNING', 'ERROR')),
    action TEXT NOT NULL,
    source TEXT,
    backup_id INTEGER REFERENCES backups (id),
    message TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS events_backup ON events (backup_id);
"""

BACKUP_COLUMNS = (
    "source", "created_at", "status", "archive_path", "size_bytes", "sha256",
    "files_count", "errors_count", "warnings_count", "duration_ms",
)


class Journal:
    """Доступ к базе журнала.

    Каждая операция открывает своё соединение: так журнал можно безопасно
    использовать из потоков веб-сервера и одновременно из cron.
    """

    def __init__(self, path: str | os.PathLike, clock: Callable[[], datetime] = datetime.now):
        self.path = Path(path)
        self._clock = clock
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with self._connect() as db:
            db.executescript(SCHEMA)
        os.chmod(self.path, 0o600)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path, timeout=10)
        try:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")
            with connection:
                yield connection
        finally:
            connection.close()

    def add_backup(self, record: BackupRecord, files: Iterable[FileRecord] = ()) -> int:
        values = [getattr(record, column) for column in BACKUP_COLUMNS]
        values[BACKUP_COLUMNS.index("created_at")] = _to_text(record.created_at)
        if record.archive_path is not None:
            values[BACKUP_COLUMNS.index("archive_path")] = str(record.archive_path)
        placeholders = ", ".join("?" * len(BACKUP_COLUMNS))
        with self._connect() as db:
            cursor = db.execute(
                f"INSERT INTO backups ({', '.join(BACKUP_COLUMNS)}) VALUES ({placeholders})",
                values,
            )
            backup_id = cursor.lastrowid
            db.executemany(
                "INSERT INTO backup_files (backup_id, path, size, sha256) VALUES (?, ?, ?, ?)",
                [(backup_id, f.path, f.size, f.sha256) for f in files],
            )
        return backup_id

    def get_backup(self, backup_id: int) -> BackupRecord:
        with self._connect() as db:
            row = db.execute("SELECT * FROM backups WHERE id = ?", (backup_id,)).fetchone()
        if row is None:
            raise BackupNotFoundError(f"Копия №{backup_id} не найдена в журнале")
        return _backup(row)

    def list_backups(
        self, source: str | None = None, include_deleted: bool = False, limit: int | None = None
    ) -> list[BackupRecord]:
        """Копии от новых к старым."""
        conditions, params = [], []
        if source is not None:
            conditions.append("source = ?")
            params.append(source)
        if not include_deleted:
            conditions.append("deleted_at IS NULL")
        query = "SELECT * FROM backups"
        if conditions:
            query += " WHERE " + " AND ".join(conditions)
        query += " ORDER BY created_at DESC, id DESC"
        if limit is not None:
            query += " LIMIT ?"
            params.append(limit)
        with self._connect() as db:
            return [_backup(row) for row in db.execute(query, params)]

    def archive_used(self, path: Path) -> bool:
        """Было ли такое имя архива у какой-либо копии, в том числе удалённой."""
        with self._connect() as db:
            query = "SELECT 1 FROM backups WHERE archive_path = ?"
            return db.execute(query, (str(path),)).fetchone() is not None

    def last_backup(self, source: str) -> BackupRecord | None:
        backups = self.list_backups(source, limit=1)
        return backups[0] if backups else None

    def list_files(self, backup_id: int) -> list[FileRecord]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT path, size, sha256 FROM backup_files WHERE backup_id = ? ORDER BY path",
                (backup_id,),
            )
            return [FileRecord(row["path"], row["size"], row["sha256"]) for row in rows]

    def set_verification(self, backup_id: int, status: str) -> None:
        with self._connect() as db:
            db.execute(
                "UPDATE backups SET verify_status = ?, verified_at = ? WHERE id = ?",
                (status, _to_text(self._clock()), backup_id),
            )

    def mark_deleted(self, backup_id: int) -> None:
        with self._connect() as db:
            db.execute(
                "UPDATE backups SET deleted_at = ? WHERE id = ?",
                (_to_text(self._clock()), backup_id),
            )

    def add_events(
        self,
        events: Iterable[tuple[str, str]],
        action: str,
        source: str | None = None,
        backup_id: int | None = None,
    ) -> None:
        """Записывает пары (уровень, сообщение) одной транзакцией."""
        moment = _to_text(self._clock())
        with self._connect() as db:
            db.executemany(
                "INSERT INTO events (ts, level, action, source, backup_id, message)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                [(moment, level, action, source, backup_id, message) for level, message in events],
            )

    def add_event(
        self,
        level: str,
        action: str,
        message: str,
        source: str | None = None,
        backup_id: int | None = None,
    ) -> None:
        self.add_events([(level, message)], action, source, backup_id)

    def list_events(
        self, limit: int = 100, level: str | None = None, backup_id: int | None = None
    ) -> list[Event]:
        """Последние события, новые сверху."""
        conditions, params = [], []
        if level:
            conditions.append("level = ?")
            params.append(level)
        if backup_id is not None:
            conditions.append("backup_id = ?")
            params.append(backup_id)
        query = "SELECT * FROM events"
        if conditions:
            query += " WHERE " + " AND ".join(conditions)
        query += " ORDER BY id DESC LIMIT ?"
        params.append(limit)
        with self._connect() as db:
            return [
                Event(
                    row["id"], datetime.fromisoformat(row["ts"]), row["level"], row["action"],
                    row["source"], row["backup_id"], row["message"],
                )
                for row in db.execute(query, params)
            ]


def _to_text(moment: datetime) -> str:
    return moment.isoformat(timespec="seconds")


def _from_text(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def _backup(row: sqlite3.Row) -> BackupRecord:
    return BackupRecord(
        id=row["id"],
        source=row["source"],
        created_at=_from_text(row["created_at"]),
        status=row["status"],
        archive_path=Path(row["archive_path"]) if row["archive_path"] else None,
        size_bytes=row["size_bytes"],
        sha256=row["sha256"],
        files_count=row["files_count"],
        errors_count=row["errors_count"],
        warnings_count=row["warnings_count"],
        duration_ms=row["duration_ms"],
        verify_status=row["verify_status"],
        verified_at=_from_text(row["verified_at"]),
        deleted_at=_from_text(row["deleted_at"]),
    )
