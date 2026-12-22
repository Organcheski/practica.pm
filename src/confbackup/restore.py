"""Восстановление файлов из копии в указанный каталог."""

from __future__ import annotations

import json
import os
import tarfile
import tempfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from .errors import RestoreError
from .formatting import describe_os_error
from .integrity import ARCHIVE_ERRORS, FILES_PREFIX, MANIFEST_NAME, sha256_bytes


@dataclass(frozen=True)
class RestoreResult:
    destination: Path
    restored: tuple[str, ...] = ()
    skipped: tuple[str, ...] = ()  # уже существуют, перезапись не разрешена
    errors: tuple[str, ...] = ()


def restore_archive(archive: Path, destination: Path, overwrite: bool = False) -> RestoreResult:
    """Распаковывает копию. Существующие файлы заменяются только при ``overwrite``.

    Пути из архива проверяются все сразу, до записи первого файла: ни один файл
    не может оказаться за пределами каталога назначения.
    """
    destination = destination.resolve()
    restored: list[str] = []
    skipped: list[str] = []
    errors: list[str] = []
    try:
        destination.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        reason = "это не каталог" if destination.exists() else describe_os_error(error)
        raise RestoreError(f"Каталог назначения {destination} недоступен: {reason}") from error
    try:
        with tarfile.open(archive, "r:gz") as tar:
            entries = json.load(tar.extractfile(MANIFEST_NAME))["files"]
            targets = [_safe_target(destination, entry["path"]) for entry in entries]
            for entry, target in zip(entries, targets, strict=True):
                name = entry["path"]
                if not overwrite and (target.exists() or target.is_symlink()):
                    skipped.append(name)
                    continue
                data = tar.extractfile(FILES_PREFIX + name).read()
                if sha256_bytes(data) != entry["sha256"]:
                    errors.append(f"{name}: не совпала контрольная сумма")
                    continue
                try:
                    _write_file(target, data, entry.get("mode", 0o600), entry.get("mtime"))
                except OSError as error:
                    errors.append(f"{name}: {describe_os_error(error)}")
                    continue
                restored.append(name)
    except ARCHIVE_ERRORS as error:
        raise RestoreError(f"Не удалось восстановить из {archive}: {error}") from error
    return RestoreResult(destination, tuple(restored), tuple(skipped), tuple(errors))


def _safe_target(destination: Path, relative: str) -> Path:
    pure = PurePosixPath(relative)
    if not pure.parts or pure.is_absolute() or ".." in pure.parts:
        raise RestoreError(f"Небезопасный путь в архиве: {relative}")
    target = destination.joinpath(*pure.parts)
    if not target.parent.resolve().is_relative_to(destination):
        raise RestoreError(f"Путь выходит за пределы каталога назначения: {relative}")
    return target


def _write_file(target: Path, data: bytes, mode: int, mtime: int | None) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    # Запись через временный файл: ссылка на месте target заменяется, а не открывается.
    descriptor, temp = tempfile.mkstemp(prefix=".restore-", dir=target.parent)
    try:
        with os.fdopen(descriptor, "wb") as file:
            file.write(data)
        os.chmod(temp, mode & 0o777)
        if mtime is not None:
            os.utime(temp, (mtime, mtime))
        os.replace(temp, target)
    finally:
        Path(temp).unlink(missing_ok=True)
