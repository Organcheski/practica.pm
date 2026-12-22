"""Модели данных модуля."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .errors import SourceNotFoundError

STATUS_OK = "ok"
STATUS_PARTIAL = "partial"
STATUS_FAILED = "failed"


@dataclass(frozen=True)
class SourceConfig:
    """Источник копирования: каталог или файл с масками включения и исключения."""

    name: str
    path: Path
    include: tuple[str, ...] = ("*",)
    exclude: tuple[str, ...] = ()
    enabled: bool = True
    keep_last: int | None = None
    description: str = ""


@dataclass(frozen=True)
class AppConfig:
    """Настройки модуля, прочитанные из файла конфигурации."""

    backup_dir: Path
    journal_path: Path
    log_file: Path
    log_level: str = "INFO"
    keep_last: int = 5
    max_age_days: int | None = None
    max_file_size: int = 50 * 1024 * 1024
    stale_after_hours: int = 26
    allowed_source_roots: tuple[Path, ...] = ()
    sources: tuple[SourceConfig, ...] = ()

    def source(self, name: str) -> SourceConfig:
        for source in self.sources:
            if source.name == name:
                return source
        raise SourceNotFoundError(f"Источник «{name}» не найден в конфигурации")

    def keep_last_for(self, name: str) -> int:
        """Глубина ротации источника: своя или общая."""
        for source in self.sources:
            if source.name == name and source.keep_last:
                return source.keep_last
        return self.keep_last


@dataclass(frozen=True)
class FileRecord:
    """Файл внутри копии (строка манифеста)."""

    path: str
    size: int
    sha256: str
    mode: int = 0o644
    mtime: int = 0


@dataclass(frozen=True)
class Problem:
    """Ошибка или предупреждение при сборе файлов."""

    path: str
    level: str  # ERROR или WARNING
    message: str


@dataclass(frozen=True)
class BackupRecord:
    """Копия источника, как она записана в журнале."""

    id: int
    source: str
    created_at: datetime
    status: str
    archive_path: Path | None = None
    size_bytes: int = 0
    sha256: str | None = None
    files_count: int = 0
    errors_count: int = 0
    warnings_count: int = 0
    duration_ms: int = 0
    verify_status: str | None = None
    verified_at: datetime | None = None
    deleted_at: datetime | None = None


@dataclass(frozen=True)
class Event:
    """Запись журнала операций."""

    id: int
    ts: datetime
    level: str
    action: str
    source: str | None
    backup_id: int | None
    message: str


@dataclass(frozen=True)
class RunResult:
    """Итог копирования одного источника."""

    source: str
    status: str
    backup_id: int
    files_count: int = 0
    size_bytes: int = 0
    problems: tuple[Problem, ...] = ()
    removed: tuple[BackupRecord, ...] = ()
    archive_path: Path | None = None
