"""Демонстрационный контур для защиты и скриншотов.

    PYTHONPATH=src python3 tools/demo.py [каталог]     # по умолчанию var/demo

Копирует ``testdata/services`` в отдельный каталог, создаёт копии за несколько
дней и имитирует два сбоя: в PostgreSQL один файл недоступен для чтения (копия
частичная), а последний архив nginx повреждён (проверка это находит).
Повторный запуск создаёт контур заново.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from datetime import datetime, timedelta
from pathlib import Path

from confbackup.config import load_config
from confbackup.logs import setup_logging
from confbackup.service import BackupService

REPO = Path(__file__).resolve().parent.parent
MARKER = ".confbackup-demo"
CONFIG = {
    "backup_dir": "backups",
    "log_file": "confbackup.log",
    "rotation": {"keep_last": 3},
    "stale_after_hours": 26,
    "allowed_source_roots": ["services"],
    "sources": [
        {"name": "nginx", "path": "services/nginx", "exclude": ["*.bak"],
         "description": "Обратный прокси портала и API"},
        {"name": "postgresql", "path": "services/postgresql",
         "description": "СУБД корпоративного портала"},
        {"name": "redis", "path": "services/redis", "include": ["*.conf"],
         "description": "Кэш портала"},
        {"name": "portal", "path": "services/portal", "keep_last": 7,
         "description": "Настройки корпоративного портала"},
    ],
}


def prepare(root: Path) -> Path:
    if root.exists() and any(root.iterdir()) and not (root / MARKER).exists():
        raise SystemExit(f"Каталог {root} не пуст и создан не этим скриптом — выберите другой")
    shutil.rmtree(root, ignore_errors=True)
    root.mkdir(parents=True)
    (root / MARKER).touch()
    shutil.copytree(REPO / "testdata" / "services", root / "services", symlinks=True)
    config_path = root / "config.json"
    config_path.write_text(json.dumps(CONFIG, ensure_ascii=False, indent=2), encoding="utf-8")
    return config_path


def history(config_path: Path) -> None:
    """Ночные копии за три дня и один ручной запуск сегодня."""
    config = load_config(config_path)
    setup_logging(config.log_file, config.log_level)
    now = datetime.now().replace(microsecond=0)
    nightly = [
        (now - timedelta(days=days)).replace(hour=2, minute=0, second=7) for days in (3, 2, 1)
    ]
    services = config_path.parent / "services"
    changes = [
        ("nginx/nginx.conf", "# увеличен лимит соединений\n"),
        ("portal/settings.ini", "# включено кэширование\n"),
        ("redis/redis.conf", "# изменён размер памяти\n"),
    ]
    for moment, (name, line) in zip(nightly, changes, strict=True):
        BackupService(config, clock=lambda moment=moment: moment).run()
        with open(services / name, "a", encoding="utf-8") as handle:
            handle.write(line)

    service = BackupService(config, clock=lambda: now - timedelta(minutes=30))
    hidden = services / "postgresql" / "pg_hba.conf"
    if os.geteuid() != 0:
        hidden.chmod(0)
    else:
        print("Запуск от root: частичная копия PostgreSQL не получится")
    try:
        results = service.run()
    finally:
        hidden.chmod(0o640)

    for result in results:
        if result.source == "nginx":
            data = bytearray(result.archive_path.read_bytes())
            data[len(data) // 2] ^= 0xFF
            result.archive_path.write_bytes(bytes(data))
        if result.source != "postgresql":
            BackupService(config, clock=lambda: now - timedelta(minutes=10)).verify(
                result.backup_id
            )


def main() -> None:
    os.umask(0o077)
    root = Path(sys.argv[1] if len(sys.argv) > 1 else REPO / "var" / "demo").resolve()
    config_path = prepare(root)
    history(config_path)
    print(f"Демонстрационный контур готов: {root}")
    print("Команды:")
    print(f"  export CONFBACKUP_CONFIG={config_path}")
    print("  PYTHONPATH=src python3 -m confbackup status")
    print("  PYTHONPATH=src python3 -m confbackup web      # http://127.0.0.1:8080/")


if __name__ == "__main__":
    main()
