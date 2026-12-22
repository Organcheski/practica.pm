"""Бизнес-логика: копирование, проверка, ротация, восстановление."""

from __future__ import annotations

import fcntl
import logging
import os
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .archiver import CollectedFile, collect_files, create_archive
from .errors import ConfBackupError, EmptySourceError, LockError, RestoreError
from .formatting import describe_os_error, format_size
from .integrity import VerifyResult, sha256_file, sidecar_path, verify_archive, write_sidecar
from .journal import Journal
from .logs import LOGGER_NAME
from .models import (
    STATUS_FAILED,
    STATUS_OK,
    STATUS_PARTIAL,
    AppConfig,
    BackupRecord,
    FileRecord,
    Problem,
    RunResult,
    SourceConfig,
)
from .restore import RestoreResult, restore_archive
from .rotation import select_expired
from .status import SourceStatus, evaluate

logger = logging.getLogger(LOGGER_NAME)


@dataclass(frozen=True)
class _Archive:
    """Созданный архив (пустой, если копия не получилась)."""

    path: Path | None = None
    records: tuple[FileRecord, ...] = ()
    sha256: str | None = None
    size: int = 0
    problems: tuple[Problem, ...] = ()


class BackupService:
    def __init__(
        self,
        config: AppConfig,
        journal: Journal | None = None,
        clock: Callable[[], datetime] = datetime.now,
    ):
        self.config = config
        self._clock = clock
        self.journal = journal or Journal(config.journal_path, clock)

    # --- копирование ---------------------------------------------------------

    def run(self, names: list[str] | None = None) -> list[RunResult]:
        """Копирует названные источники; без имён — все включённые."""
        sources = self._select(names, enabled_only=True)
        with self._lock():
            return [self._backup(source) for source in sources]

    def _select(self, names: list[str] | None, enabled_only: bool = False) -> list[SourceConfig]:
        """Названные источники (в том числе отключённые) или все из конфигурации."""
        if names:
            return [self.config.source(name) for name in names]
        return [s for s in self.config.sources if s.enabled or not enabled_only]

    def _backup(self, source: SourceConfig) -> RunResult:
        self._remove_leftovers(source.name)
        started = time.monotonic()
        created_at = self._clock().replace(microsecond=0)
        collected = collect_files(source, self.config.max_file_size)
        problems = list(collected.problems)
        archive = _Archive()
        try:
            archive = self._make_archive(source, collected.files, created_at)
            problems.extend(archive.problems)
            status = STATUS_OK
            if any(problem.level == "ERROR" for problem in problems):
                status = STATUS_PARTIAL
        except (EmptySourceError, OSError, ConfBackupError) as error:
            problems.extend(getattr(error, "problems", ()))
            reason = describe_os_error(error) if isinstance(error, OSError) else str(error)
            problems.append(Problem(source.name, "ERROR", f"Копия не создана. {reason}"))
            status = STATUS_FAILED

        record = BackupRecord(
            id=0,
            source=source.name,
            created_at=created_at,
            status=status,
            archive_path=archive.path,
            size_bytes=archive.size,
            sha256=archive.sha256,
            files_count=len(archive.records),
            errors_count=sum(p.level == "ERROR" for p in problems),
            warnings_count=sum(p.level == "WARNING" for p in problems),
            duration_ms=int((time.monotonic() - started) * 1000),
        )
        backup_id = self._register(record, archive.records, problems)
        removed = self._rotate_source(source.name) if status != STATUS_FAILED else []
        return RunResult(
            source.name, status, backup_id, len(archive.records), archive.size,
            tuple(problems), tuple(removed), archive.path,
        )

    def _make_archive(
        self, source: SourceConfig, files: tuple[CollectedFile, ...], created_at: datetime
    ) -> _Archive:
        """Архив, файл .sha256 и контрольное чтение; при ошибке файлы удаляются."""
        if not files:
            raise EmptySourceError("Нет файлов для копирования")
        path = self._archive_path(source.name, created_at)
        try:
            result = create_archive(source, files, path, created_at)
            digest = sha256_file(path)
            write_sidecar(path, digest)
            check = verify_archive(path, digest)
            if not check.ok:
                raise ConfBackupError("Контрольное чтение: " + "; ".join(check.errors))
            return _Archive(path, result.records, digest, path.stat().st_size, result.problems)
        except BaseException:
            self._remove_files(path)
            raise

    def _register(
        self, record: BackupRecord, files: tuple[FileRecord, ...], problems: list[Problem]
    ) -> int:
        """Записывает копию и все события о ней в журнал."""
        backup_id = self.journal.add_backup(record, files)
        events = [(p.level, f"{p.path}: {p.message}") for p in problems]
        if record.status != STATUS_FAILED:
            kind = "копия" if record.status == STATUS_OK else "неполная копия"
            size = format_size(record.size_bytes)
            message = f"Создана {kind} №{backup_id}: файлов {len(files)}, {size}"
            events.append(("INFO" if record.status == STATUS_OK else "WARNING", message))
        self._events(events, "backup", record.source, backup_id)
        return backup_id

    def _remove_leftovers(self, name: str) -> None:
        """Временные файлы прерванных запусков. Вызывается только под блокировкой."""
        for part in (self.config.backup_dir / name).glob("*.part"):
            try:
                part.unlink()
            except OSError as error:
                message = f"Не удалось удалить {part.name}: {describe_os_error(error)}"
                self._event("ERROR", "backup", message, name)
            else:
                message = f"Удалён временный файл прерванного запуска: {part.name}"
                self._event("WARNING", "backup", message, name)

    @staticmethod
    def _remove_files(archive: Path | None) -> None:
        if archive is None:
            return
        for path in (archive, sidecar_path(archive)):
            with suppress(OSError):
                path.unlink(missing_ok=True)

    def _archive_path(self, name: str, created_at: datetime) -> Path:
        directory = self.config.backup_dir / name
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        stem = f"{name}-{created_at:%Y%m%d-%H%M%S}"
        path = directory / f"{stem}.tar.gz"
        number = 2
        while path.exists() or self.journal.archive_used(path):
            path = directory / f"{stem}-{number}.tar.gz"
            number += 1
        return path

    # --- проверка и восстановление -------------------------------------------

    def verify(self, backup_id: int) -> VerifyResult:
        backup = self._existing_backup(backup_id)
        result = verify_archive(backup.archive_path, backup.sha256)
        self.journal.set_verification(backup_id, result.status)
        if result.ok:
            message = f"Копия №{backup_id} проверена, файлов: {result.files_checked}"
            self._event("INFO", "verify", message, backup.source, backup_id)
        else:
            message = f"Копия №{backup_id}: {'; '.join(result.errors)}"
            self._event("ERROR", "verify", message, backup.source, backup_id)
        return result

    def restore(
        self, backup_id: int, destination: Path, overwrite: bool = False
    ) -> RestoreResult:
        check = self.verify(backup_id)
        if not check.ok:
            raise RestoreError(
                "Копия не прошла проверку, восстановление отменено: " + "; ".join(check.errors)
            )
        backup = self.journal.get_backup(backup_id)
        result = restore_archive(backup.archive_path, Path(destination), overwrite)
        message = (
            f"Копия №{backup_id} восстановлена в {result.destination}: "
            f"файлов {len(result.restored)}, пропущено {len(result.skipped)}, "
            f"ошибок {len(result.errors)}"
        )
        level = "ERROR" if result.errors else "INFO"
        self._event(level, "restore", message, backup.source, backup_id)
        return result

    def _existing_backup(self, backup_id: int) -> BackupRecord:
        backup = self.journal.get_backup(backup_id)
        if backup.deleted_at:
            raise ConfBackupError(f"Копия №{backup_id} уже удалена ротацией")
        if backup.archive_path is None:
            raise ConfBackupError(f"Копия №{backup_id} не была создана, проверять нечего")
        return backup

    # --- ротация -------------------------------------------------------------

    def rotate(self, names: list[str] | None = None, dry_run: bool = False) -> list[BackupRecord]:
        selected = [source.name for source in self._select(names)]
        if dry_run:
            return [backup for name in selected for backup in self._expired(name)]
        with self._lock():
            return [backup for name in selected for backup in self._rotate_source(name)]

    def _expired(self, name: str) -> list[BackupRecord]:
        return select_expired(
            self.journal.list_backups(name),
            self.config.keep_last_for(name),
            self.config.max_age_days,
            self._clock(),
        )

    def _rotate_source(self, name: str) -> list[BackupRecord]:
        removed = []
        for backup in self._expired(name):
            try:
                backup.archive_path.unlink(missing_ok=True)
                sidecar_path(backup.archive_path).unlink(missing_ok=True)
            except OSError as error:
                message = f"Не удалось удалить копию №{backup.id}: {describe_os_error(error)}"
                self._event("ERROR", "rotate", message, name, backup.id)
                continue
            self.journal.mark_deleted(backup.id)
            self._event("INFO", "rotate", f"Удалена старая копия №{backup.id}", name, backup.id)
            removed.append(backup)
        return removed

    # --- состояние -----------------------------------------------------------

    def status(self) -> list[SourceStatus]:
        now = self._clock()
        return [
            evaluate(source, self.journal.last_backup(source.name), now,
                     self.config.stale_after_hours)
            for source in self.config.sources
        ]

    # --- служебное -----------------------------------------------------------

    @contextmanager
    def _lock(self) -> Iterator[None]:
        """Не даёт двум копированиям (cron и веб) идти одновременно."""
        self.config.backup_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        descriptor = os.open(self.config.backup_dir / ".lock", os.O_WRONLY | os.O_CREAT, 0o600)
        with os.fdopen(descriptor, "w") as file:
            try:
                fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise LockError("Копирование уже выполняется другим процессом") from None
            yield

    def _event(
        self, level: str, action: str, message: str, source: str, backup_id: int | None = None
    ) -> None:
        self._events([(level, message)], action, source, backup_id)

    def _events(
        self,
        events: list[tuple[str, str]],
        action: str,
        source: str,
        backup_id: int | None = None,
    ) -> None:
        """События в журнал (одной транзакцией) и в лог."""
        self.journal.add_events(events, action, source, backup_id)
        for level, message in events:
            logger.log(getattr(logging, level), "%s [%s] %s", action, source, message)
