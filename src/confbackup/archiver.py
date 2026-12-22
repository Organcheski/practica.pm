"""Сбор файлов источника и упаковка в tar.gz."""

from __future__ import annotations

import io
import json
import os
import stat
import tarfile
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from fnmatch import fnmatchcase
from pathlib import Path

from .errors import EmptySourceError
from .formatting import describe_os_error
from .integrity import FILES_PREFIX, MANIFEST_NAME, sha256_bytes
from .models import FileRecord, Problem, SourceConfig

FORMAT_VERSION = 1
# У tarfile по умолчанию 9: на текстах в 4 раза медленнее при выигрыше в размере 3 %.
COMPRESS_LEVEL = 6


@dataclass(frozen=True)
class CollectedFile:
    path: Path  # где лежит на диске
    relative: str  # путь внутри источника


@dataclass(frozen=True)
class CollectResult:
    files: tuple[CollectedFile, ...]
    problems: tuple[Problem, ...]


@dataclass(frozen=True)
class ArchiveResult:
    records: tuple[FileRecord, ...]
    problems: tuple[Problem, ...]


def matches(relative: str, patterns: Iterable[str]) -> bool:
    """Маска без «/» сравнивается с именем файла, с «/» — с путём от источника."""
    name = relative.rsplit("/", 1)[-1]
    return any(fnmatchcase(relative if "/" in mask else name, mask) for mask in patterns)


def collect_files(source: SourceConfig, max_size: int) -> CollectResult:
    """Список файлов источника. Ошибки и пропуски не прерывают обход."""
    root = source.path
    files: list[CollectedFile] = []
    problems: list[Problem] = []

    def relative_name(path: str | os.PathLike) -> str:
        path = Path(path)
        return path.relative_to(root).as_posix() if path != root else str(root)

    def add(path: Path, relative: str) -> None:
        if not matches(relative, source.include) or matches(relative, source.exclude):
            return
        problem = _check_file(path, relative, root, max_size)
        if problem:
            problems.append(problem)
        else:
            files.append(CollectedFile(path, relative))

    try:
        mode = root.stat().st_mode
    except OSError as error:
        return CollectResult((), (Problem(str(root), "ERROR", describe_os_error(error)),))
    if stat.S_ISREG(mode):
        add(root, root.name)
        return CollectResult(tuple(files), tuple(problems))

    def on_error(error: OSError) -> None:
        problems.append(
            Problem(relative_name(error.filename), "ERROR", describe_os_error(error))
        )

    for directory, dirnames, filenames in os.walk(root, onerror=on_error):
        directory = Path(directory)
        keep = []
        for name in sorted(dirnames):
            relative = relative_name(directory / name)
            if matches(relative, source.exclude):
                continue
            if (directory / name).is_symlink():
                problems.append(Problem(relative, "WARNING", "Ссылка на каталог пропущена"))
                continue
            keep.append(name)
        dirnames[:] = keep
        for name in sorted(filenames):
            add(directory / name, relative_name(directory / name))
    return CollectResult(tuple(files), tuple(problems))


def _check_file(path: Path, relative: str, root: Path, max_size: int) -> Problem | None:
    """Причина, по которой файл нельзя копировать, или None."""
    try:
        relative.encode("utf-8")
    except UnicodeEncodeError:
        safe = relative.encode("utf-8", "replace").decode("utf-8")
        return Problem(safe, "WARNING", "Имя файла не в UTF-8, файл пропущен")
    try:
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode):
            target = path.resolve(strict=True)
            if not target.is_relative_to(root.resolve()):
                return Problem(relative, "WARNING", "Ссылка за пределы источника пропущена")
            info = path.stat()
    except (FileNotFoundError, RuntimeError):
        return Problem(relative, "WARNING", "Битая ссылка пропущена")
    except OSError as error:
        return Problem(relative, "ERROR", describe_os_error(error))
    if not stat.S_ISREG(info.st_mode):
        return Problem(relative, "WARNING", "Не обычный файл, пропущен")
    if info.st_size > max_size:
        return Problem(relative, "WARNING", "Файл больше max_file_size_mb, пропущен")
    return None


def create_archive(
    source: SourceConfig, files: Iterable[CollectedFile], dest: Path, created_at: datetime
) -> ArchiveResult:
    """Пишет архив в ``dest``.

    Архив создаётся во временном файле ``*.part`` и переименовывается только
    после успешной записи. Каждый файл читается один раз: в архив попадают
    ровно те байты, для которых посчитана контрольная сумма.
    """
    part = dest.with_name(dest.name + ".part")
    records: list[FileRecord] = []
    problems: list[Problem] = []
    try:
        descriptor = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "wb") as raw:
            with tarfile.open(fileobj=raw, mode="w:gz", compresslevel=COMPRESS_LEVEL) as tar:
                for item in files:
                    try:
                        with open(item.path, "rb") as file:
                            info = os.fstat(file.fileno())
                            data = file.read()
                    except OSError as error:
                        problems.append(Problem(item.relative, "ERROR", describe_os_error(error)))
                        continue
                    record = FileRecord(
                        item.relative, len(data), sha256_bytes(data),
                        stat.S_IMODE(info.st_mode), int(info.st_mtime),
                    )
                    _add_member(tar, FILES_PREFIX + record.path, data, record.mode, record.mtime)
                    records.append(record)
                if not records:
                    raise EmptySourceError("Не скопирован ни один файл", tuple(problems))
                manifest = {
                    "format": FORMAT_VERSION,
                    "source": source.name,
                    "source_path": str(source.path),
                    "created_at": created_at.isoformat(timespec="seconds"),
                    "files": [vars(record) for record in records],
                }
                body = json.dumps(manifest, indent=2).encode("ascii")
                _add_member(tar, MANIFEST_NAME, body, 0o600, int(created_at.timestamp()))
            raw.flush()
            os.fsync(raw.fileno())
        os.replace(part, dest)
    finally:
        part.unlink(missing_ok=True)
    return ArchiveResult(tuple(records), tuple(problems))


def _add_member(tar: tarfile.TarFile, name: str, data: bytes, mode: int, mtime: int) -> None:
    info = tarfile.TarInfo(name)
    info.size = len(data)
    info.mode = mode
    info.mtime = mtime
    tar.addfile(info, io.BytesIO(data))
