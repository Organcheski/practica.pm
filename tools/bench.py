"""Замеры времени копирования для отчёта о рефакторинге.

    PYTHONPATH=src python tools/bench.py

Сценарии: много мелких файлов (NFR-01), крупный объём текста (сжатие),
много файлов без права чтения (запись событий в журнал). Для каждого — медиана
трёх запусков.
"""

from __future__ import annotations

import json
import os
import random
import statistics
import tempfile
import time
from pathlib import Path

from confbackup.config import load_config
from confbackup.logs import setup_logging
from confbackup.service import BackupService


def config_text(rng: random.Random, size: int) -> bytes:
    """Текст, похожий на конфигурацию: повторяющиеся ключи, разные значения."""
    lines, length = [], 0
    while length < size:
        key = rng.choice(("listen", "server_name", "timeout", "max_connections", "path"))
        line = f"{key}_{rng.randrange(500)} = {rng.getrandbits(32):x}  # section {length % 97}\n"
        lines.append(line)
        length += len(line)
    return "".join(lines).encode()[:size]


def make_files(directory: Path, count: int, size: int) -> None:
    rng = random.Random(23)
    for index in range(count):
        folder = directory / f"d{index // 100}"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"f{index}.conf").write_bytes(config_text(rng, size))


def measure(root: Path, name: str, repeats: int = 3) -> tuple[float, int]:
    config_path = root / "config.json"
    config_path.write_text(json.dumps({
        "backup_dir": "backups", "rotation": {"keep_last": 1},
        "sources": [{"name": name, "path": name}],
    }))
    setup_logging(root / "bench.log", "INFO")
    timings = []
    size = 0
    for _ in range(repeats):
        service = BackupService(load_config(config_path))
        started = time.perf_counter()
        [result] = service.run()
        timings.append(time.perf_counter() - started)
        size = result.size_bytes
    return statistics.median(timings), size


def main() -> None:
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        make_files(root / "small", 1000, 10 * 1024)
        make_files(root / "large", 50, 2 * 1024 * 1024)
        make_files(root / "denied", 2000, 100)
        make_files(root / "denied" / "readable", 1, 100)
        for path in (root / "denied").glob("d*/*.conf"):
            path.chmod(0)
        for name, title in (("small", "1000 файлов по 10 КиБ"),
                            ("large", "50 файлов по 2 МиБ (100 МиБ)"),
                            ("denied", "2000 файлов без права чтения")):
            seconds, size = measure(root, name)
            print(f"{title:<32} {seconds:6.2f} с   архив {size / 1024 / 1024:6.2f} МиБ")


if __name__ == "__main__":
    if os.geteuid() == 0:
        raise SystemExit("Замер с правами доступа нужно запускать не от root")
    main()
