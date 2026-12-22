"""Загрузка, проверка и сохранение конфигурации (слой данных).

Конфигурация — JSON-файл. Относительные пути считаются от каталога, в котором
лежит этот файл, поэтому запуск из cron не зависит от текущего каталога.
"""

from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path

from .errors import ConfigError, SourceNotFoundError
from .models import AppConfig, SourceConfig

NAME_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")
TOP_KEYS = {
    "backup_dir", "journal", "log_file", "log_level", "rotation",
    "max_file_size_mb", "stale_after_hours", "allowed_source_roots", "sources",
}
ROTATION_KEYS = {"keep_last", "max_age_days"}
SOURCE_KEYS = {"name", "path", "include", "exclude", "enabled", "keep_last", "description"}


def load_config(path: str | os.PathLike) -> AppConfig:
    path = Path(path)
    return parse_config(read_raw(path), path.resolve().parent)


def read_raw(path: Path) -> dict:
    """Читает JSON конфигурации без проверки значений."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise ConfigError(f"Файл конфигурации не найден: {path}") from None
    except (OSError, UnicodeDecodeError) as error:
        raise ConfigError(f"Не удалось прочитать конфигурацию {path}: {error}") from None
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as error:
        raise ConfigError(
            f"Ошибка JSON в {path}: строка {error.lineno}, позиция {error.colno}: {error.msg}"
        ) from None
    if not isinstance(raw, dict):
        raise ConfigError("Конфигурация должна быть JSON-объектом")
    return raw


def parse_config(raw: dict, base_dir: Path) -> AppConfig:
    """Проверяет значения и превращает словарь в AppConfig."""
    _check_keys(raw, TOP_KEYS, "конфигурации")
    backup_dir = _resolve(base_dir, _text(raw, "backup_dir"))
    journal = _resolve(base_dir, _text(raw, "journal", str(backup_dir / "journal.db")))
    log_file = _resolve(base_dir, _text(raw, "log_file", str(backup_dir / "confbackup.log")))
    log_level = _text(raw, "log_level", "INFO").upper()
    if log_level not in LOG_LEVELS:
        raise ConfigError(f"log_level: допустимы значения {', '.join(LOG_LEVELS)}")

    rotation = raw.get("rotation", {})
    if not isinstance(rotation, dict):
        raise ConfigError("rotation должен быть объектом")
    _check_keys(rotation, ROTATION_KEYS, "rotation")
    keep_last = _positive_int(rotation.get("keep_last", 5), "rotation.keep_last")
    max_age_days = rotation.get("max_age_days")
    if max_age_days is not None:
        max_age_days = _positive_int(max_age_days, "rotation.max_age_days")

    max_size_mb = _positive_int(raw.get("max_file_size_mb", 50), "max_file_size_mb")
    stale_after = _positive_int(raw.get("stale_after_hours", 26), "stale_after_hours")
    roots = tuple(
        _resolve(base_dir, item) for item in _str_list(raw, "allowed_source_roots", [])
    )

    items = raw.get("sources", [])
    if not isinstance(items, list):
        raise ConfigError("sources должен быть списком")
    sources: list[SourceConfig] = []
    names: set[str] = set()
    for index, item in enumerate(items):
        name = item.get("name") if isinstance(item, dict) else None
        valid = isinstance(name, str) and NAME_PATTERN.fullmatch(name)
        where = f"Источник «{name}»" if valid else f"Источник №{index + 1}"
        source = parse_source(item, base_dir, where)
        if source.name in names:
            raise ConfigError(f"Имя источника «{source.name}» повторяется")
        names.add(source.name)
        _check_location(source, backup_dir, roots)
        sources.append(source)

    return AppConfig(
        backup_dir=backup_dir,
        journal_path=journal,
        log_file=log_file,
        log_level=log_level,
        keep_last=keep_last,
        max_age_days=max_age_days,
        max_file_size=max_size_mb * 1024 * 1024,
        stale_after_hours=stale_after,
        allowed_source_roots=roots,
        sources=tuple(sources),
    )


def parse_source(item: object, base_dir: Path, where: str = "source") -> SourceConfig:
    if not isinstance(item, dict):
        raise ConfigError(f"{where}: источник должен быть объектом")
    _check_keys(item, SOURCE_KEYS, where)
    name = item.get("name")
    if not isinstance(name, str) or not NAME_PATTERN.fullmatch(name):
        raise ConfigError(
            f"{where}: имя источника — латинские буквы, цифры, «-» и «_», не длиннее 64 символов"
        )
    path = item.get("path")
    if not isinstance(path, str) or not path.strip():
        raise ConfigError(f"{where}: не указан путь path")
    enabled = item.get("enabled", True)
    if not isinstance(enabled, bool):
        raise ConfigError(f"{where}, enabled: ожидается true или false")
    keep_last = item.get("keep_last")
    if keep_last is not None:
        keep_last = _positive_int(keep_last, f"{where}, keep_last")
    description = item.get("description", "")
    if not isinstance(description, str):
        raise ConfigError(f"{where}, description: ожидается строка")
    return SourceConfig(
        name=name,
        path=_resolve(base_dir, path.strip()),
        include=tuple(_str_list(item, "include", ["*"])),
        exclude=tuple(_str_list(item, "exclude", [])),
        enabled=enabled,
        keep_last=keep_last,
        description=description,
    )


class ConfigStore:
    """Изменение списка источников в файле конфигурации.

    Перед записью новая конфигурация проверяется целиком, а файл заменяется
    атомарно — неверные данные не могут испортить рабочую конфигурацию.
    """

    def __init__(self, path: str | os.PathLike):
        self.path = Path(path)

    def load(self) -> AppConfig:
        return load_config(self.path)

    def raw_source(self, name: str) -> dict:
        raw = read_raw(self.path)
        return raw["sources"][self._index(raw, name)]

    def add_source(self, data: dict) -> None:
        raw = read_raw(self.path)
        raw.setdefault("sources", []).append(data)
        self._save(raw)

    def update_source(self, name: str, data: dict) -> None:
        raw = read_raw(self.path)
        raw["sources"][self._index(raw, name)] = data
        self._save(raw)

    def remove_source(self, name: str) -> None:
        raw = read_raw(self.path)
        del raw["sources"][self._index(raw, name)]
        self._save(raw)

    @staticmethod
    def _index(raw: dict, name: str) -> int:
        for index, item in enumerate(raw.get("sources", [])):
            if isinstance(item, dict) and item.get("name") == name:
                return index
        raise SourceNotFoundError(f"Источник «{name}» не найден в конфигурации")

    def _save(self, raw: dict) -> None:
        parse_config(raw, self.path.resolve().parent)
        temp = self.path.with_name(self.path.name + ".tmp")
        temp.write_text(json.dumps(raw, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        shutil.copymode(self.path, temp)
        os.replace(temp, self.path)


def _resolve(base_dir: Path, value: str) -> Path:
    path = Path(os.path.expandvars(value)).expanduser()
    if not path.is_absolute():
        path = base_dir / path
    return Path(os.path.normpath(path))


def _check_location(source: SourceConfig, backup_dir: Path, roots: tuple[Path, ...]) -> None:
    path = source.path.resolve()
    backups = backup_dir.resolve()
    if backups.is_relative_to(path) or path.is_relative_to(backups):
        raise ConfigError(
            f"Источник «{source.name}» и каталог копий не должны быть вложены друг в друга"
        )
    if roots and not any(path.is_relative_to(root.resolve()) for root in roots):
        raise ConfigError(
            f"Источник «{source.name}» ({source.path}) вне разрешённых allowed_source_roots"
        )


def _check_keys(data: dict, allowed: set[str], where: str) -> None:
    unknown = sorted(set(data) - allowed)
    if unknown:
        raise ConfigError(f"Неизвестные параметры в {where}: {', '.join(unknown)}")


def _text(data: dict, key: str, default: str | None = None) -> str:
    value = data.get(key, default)
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{key}: ожидается непустая строка")
    return value


def _str_list(data: dict, key: str, default: list[str]) -> list[str]:
    value = data.get(key, default)
    if not isinstance(value, list) or not all(isinstance(item, str) and item for item in value):
        raise ConfigError(f"{key}: ожидается список непустых строк")
    return value


def _positive_int(value: object, where: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ConfigError(f"{where}: ожидается целое число не меньше 1")
    return value
