"""Контрольные суммы и проверка целостности копий."""

from __future__ import annotations

import hashlib
import json
import tarfile
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

CHUNK_SIZE = 1024 * 1024
MANIFEST_NAME = "manifest.json"
FILES_PREFIX = "files/"
# Всё, чем чтение повреждённого tar.gz может закончиться вместо данных.
ARCHIVE_ERRORS = (tarfile.TarError, zlib.error, EOFError, OSError, KeyError, ValueError, TypeError)


@dataclass(frozen=True)
class VerifyResult:
    """Итог проверки копии: ok, corrupted или missing."""

    status: str
    errors: tuple[str, ...] = ()
    files_checked: int = 0

    @property
    def ok(self) -> bool:
        return self.status == "ok"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_stream(stream: BinaryIO) -> str:
    """SHA-256 потока, читается блоками по 1 МиБ."""
    digest = hashlib.sha256()
    while chunk := stream.read(CHUNK_SIZE):
        digest.update(chunk)
    return digest.hexdigest()


def sha256_file(path: Path) -> str:
    with open(path, "rb") as file:
        return sha256_stream(file)


def sidecar_path(archive: Path) -> Path:
    return archive.with_name(archive.name + ".sha256")


def write_sidecar(archive: Path, digest: str) -> Path:
    """Файл контрольной суммы в формате ``sha256sum -c``."""
    path = sidecar_path(archive)
    path.write_text(f"{digest}  {archive.name}\n", encoding="utf-8")
    path.chmod(0o600)
    return path


def read_sidecar(archive: Path) -> str | None:
    try:
        parts = sidecar_path(archive).read_text(encoding="utf-8", errors="replace").split()
    except FileNotFoundError:
        return None
    return parts[0] if parts else ""


def verify_archive(archive: Path, expected_sha256: str | None = None) -> VerifyResult:
    """Проверяет сумму архива и каждого файла внутри по манифесту."""
    if not archive.is_file():
        return VerifyResult("missing", (f"Архив не найден: {archive}",))
    errors: list[str] = []
    checked = 0
    try:
        actual = sha256_file(archive)
        if expected_sha256 and actual != expected_sha256:
            errors.append("Контрольная сумма архива не совпадает с записью в журнале")
        sidecar = read_sidecar(archive)
        if sidecar is not None and sidecar != actual:
            errors.append("Контрольная сумма архива не совпадает с файлом .sha256")
        manifest, digests = _read_contents(archive)
        checked = _compare(manifest, digests, errors)
    except ARCHIVE_ERRORS as error:
        errors.append(f"Архив повреждён: {str(error) or type(error).__name__}")
    return VerifyResult("corrupted" if errors else "ok", tuple(errors), checked)


def _read_contents(archive: Path) -> tuple[dict, dict[str, str]]:
    """Читает архив за один проход: манифест и суммы всех остальных элементов."""
    manifest = None
    digests: dict[str, str] = {}
    with tarfile.open(archive, "r:gz") as tar:
        for member in tar:
            stream = tar.extractfile(member) if member.isfile() else None
            if member.name == MANIFEST_NAME and stream:
                manifest = json.load(stream)
            else:
                digests[member.name] = sha256_stream(stream) if stream else ""
        # tarfile останавливается на маркере конца архива; дочитываем поток, чтобы
        # gzip проверил CRC и длину в конце файла.
        while tar.fileobj.read(CHUNK_SIZE):
            pass
    if manifest is None:
        raise ValueError("в архиве нет manifest.json")
    return manifest, digests


def _compare(manifest: dict, digests: dict[str, str], errors: list[str]) -> int:
    checked = 0
    for entry in manifest["files"]:
        digest = digests.pop(FILES_PREFIX + entry["path"], None)
        if digest is None:
            errors.append(f"В архиве нет файла {entry['path']}")
            continue
        if digest != entry["sha256"]:
            errors.append(f"Не совпадает контрольная сумма файла {entry['path']}")
        checked += 1
    if digests:
        errors.append("В архиве есть лишние элементы: " + ", ".join(sorted(digests)))
    return checked
