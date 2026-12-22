"""Настройка файла журнала (logging)."""

from __future__ import annotations

import logging
import sys
from pathlib import Path

LOGGER_NAME = "confbackup"


def setup_logging(log_file: Path, level: str) -> None:
    logger = logging.getLogger(LOGGER_NAME)
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()
    logger.setLevel(level)
    logger.propagate = False
    try:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        handler: logging.Handler = logging.FileHandler(log_file, encoding="utf-8")
    except OSError as error:
        print(f"Предупреждение: лог {log_file} недоступен ({error.strerror})", file=sys.stderr)
        handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(message)s"))
    logger.addHandler(handler)
