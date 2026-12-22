"""Общие подписи и форматирование для командной строки и веб-интерфейса."""

from __future__ import annotations

import errno
import sqlite3
from datetime import datetime

RUN_STATUS = {"ok": "успешно", "partial": "частично", "failed": "ошибка"}
VERIFY_STATUS = {
    "ok": "проверена",
    "corrupted": "повреждена",
    "missing": "архив не найден",
    None: "не проверялась",
}
STATE = {
    "ok": "в порядке",
    "partial": "неполная копия",
    "failed": "ошибка копирования",
    "corrupted": "копия повреждена",
    "missing": "архив не найден",
    "stale": "копия устарела",
    "no_backup": "копий нет",
    "disabled": "отключён",
}
LEVEL = {"INFO": "инфо", "WARNING": "внимание", "ERROR": "ошибка"}
ACTION = {
    "backup": "копирование",
    "verify": "проверка",
    "rotate": "ротация",
    "restore": "восстановление",
}
OS_ERRORS = {
    errno.EACCES: "Нет доступа (Permission denied)",
    errno.EPERM: "Нет доступа (Operation not permitted)",
    errno.ENOENT: "Файл или каталог не найден",
    errno.EEXIST: "Файл с таким именем уже существует",
    errno.EISDIR: "По этому пути находится каталог",
    errno.ENOTDIR: "Часть пути не является каталогом",
    errno.ENOSPC: "Нет места на диске",
    errno.EROFS: "Файловая система доступна только для чтения",
}
DB_ERRORS = {
    "unable to open database file": "не удаётся открыть файл",
    "database is locked": "база занята другим процессом",
    "file is not a database": "файл повреждён или не является базой SQLite",
    "database disk image is malformed": "база повреждена",
    "attempt to write a readonly database": "база доступна только для чтения",
}


def describe_os_error(error: OSError) -> str:
    return OS_ERRORS.get(error.errno) or f"Ошибка ввода-вывода: {error.strerror or error}"


def describe_error(error: Exception) -> str:
    """Сообщение об ошибке ОС или базы с указанием файла, если он известен."""
    if isinstance(error, sqlite3.Error):
        return f"Журнал: {DB_ERRORS.get(str(error), error)}"
    if isinstance(error, OSError):
        name = f": {error.filename}" if error.filename else ""
        return describe_os_error(error) + name
    return str(error)


def format_size(size: int) -> str:
    if size < 1024:
        return f"{size} Б"
    value = size / 1024
    for unit in ("КиБ", "МиБ", "ГиБ"):
        if value < 1024 or unit == "ГиБ":
            break
        value /= 1024
    return f"{value:.1f}".replace(".", ",") + f" {unit}"


def format_time(moment: datetime | None) -> str:
    return moment.strftime("%d.%m.%Y %H:%M:%S") if moment else "—"
