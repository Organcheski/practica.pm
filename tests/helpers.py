"""Вспомогательные функции тестов."""

import io
import json
import tarfile
from pathlib import Path

from confbackup.integrity import sha256_bytes

FILES = {"a.conf": b"a = 1\n", "dir/b.conf": b"b = 2\n" * 100}


def build_archive(path: Path, files=FILES, manifest=None, extra=()) -> Path:
    """Архив в формате модуля; ``manifest=False`` — без манифеста."""
    if manifest is None:
        manifest = {"files": [{"path": n, "sha256": sha256_bytes(d)} for n, d in files.items()]}
    members = [(f"files/{name}", data) for name, data in files.items()]
    if manifest is not False:
        members.append(("manifest.json", json.dumps(manifest).encode()))
    with tarfile.open(path, "w:gz") as tar:
        for name, data in [*members, *extra]:
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return path
