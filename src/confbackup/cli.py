"""Командный интерфейс модуля confbackup.

Коды возврата: 0 — успех, 1 — ошибки копирования или проверки,
2 — ошибка настроек или неверные параметры.
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

from . import __version__
from .config import load_config
from .errors import ConfBackupError, ConfigError, SourceNotFoundError
from .formatting import (
    ACTION,
    LEVEL,
    RUN_STATUS,
    STATE,
    VERIFY_STATUS,
    describe_error,
    format_size,
    format_time,
)
from .logs import setup_logging
from .models import STATUS_OK, AppConfig
from .service import BackupService
from .status import summary

DEFAULT_CONFIGS = ("confbackup.json", "/etc/confbackup/config.json")
EXIT_OK, EXIT_FAILURE, EXIT_USAGE = 0, 1, 2
MARKS = {"ok": "[OK]", "partial": "[ЧАСТИЧНО]", "failed": "[ОШИБКА]"}


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--config", default=argparse.SUPPRESS, help="файл конфигурации")

    parser = argparse.ArgumentParser(
        prog="confbackup",
        description="Резервное копирование конфигураций внутренних сервисов",
    )
    parser.add_argument("--version", action="version", version=f"confbackup {__version__}")
    parser.add_argument("--config", help="файл конфигурации (или переменная CONFBACKUP_CONFIG)")
    commands = parser.add_subparsers(dest="command", metavar="КОМАНДА")

    def command(name: str, help_text: str, handler) -> argparse.ArgumentParser:
        sub = commands.add_parser(name, help=help_text, description=help_text, parents=[common])
        sub.set_defaults(handler=handler)
        return sub

    command("sources", "список источников из конфигурации", cmd_sources)

    sub = command("run", "создать копии", cmd_run)
    sub.add_argument("-s", "--source", action="append", help="только этот источник")

    sub = command("list", "список копий", cmd_list)
    sub.add_argument("-s", "--source")
    sub.add_argument("--all", action="store_true", help="включая удалённые ротацией")

    sub = command("show", "файлы одной копии", cmd_show)
    sub.add_argument("backup_id", type=int, metavar="№")

    sub = command("verify", "проверить контрольные суммы", cmd_verify)
    sub.add_argument("backup_ids", type=int, nargs="*", metavar="№",
                     help="без номеров — последние копии всех источников")
    sub.add_argument("--all", action="store_true", help="все копии")

    sub = command("restore", "восстановить копию в каталог", cmd_restore)
    sub.add_argument("backup_id", type=int, metavar="№")
    sub.add_argument("--dest", required=True, help="каталог назначения")
    sub.add_argument("--force", action="store_true", help="заменять существующие файлы")

    sub = command("rotate", "удалить лишние копии", cmd_rotate)
    sub.add_argument("-s", "--source", action="append")
    sub.add_argument("--dry-run", action="store_true", help="только показать")

    sub = command("log", "журнал операций", cmd_log)
    sub.add_argument("--limit", type=int, default=20)
    sub.add_argument("--level", choices=("INFO", "WARNING", "ERROR"))

    sub = command("status", "состояние копий (для мониторинга)", cmd_status)
    sub.add_argument("--json", action="store_true", help="вывод в JSON")

    sub = command("web", "веб-интерфейс", None)
    sub.add_argument("--host", default="127.0.0.1")
    sub.add_argument("--port", type=int, default=8080)
    sub.add_argument("--no-password", action="store_true",
                     help="разрешить доступ без пароля не только с localhost")
    return parser


def find_config(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit)
    if env := os.environ.get("CONFBACKUP_CONFIG"):
        return Path(env)
    for candidate in DEFAULT_CONFIGS:
        if Path(candidate).is_file():
            return Path(candidate)
    raise ConfigError("Не указан файл конфигурации: --config или CONFBACKUP_CONFIG")


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return EXIT_USAGE
    previous_umask = os.umask(0o077)  # всё создаваемое доступно только владельцу
    config = None
    try:
        config_path = find_config(args.config)
        config = load_config(config_path)
        setup_logging(config.log_file, config.log_level)
        if args.command == "web":
            from .web import serve

            serve(config_path, args.host, args.port,
                  password=os.environ.get("CONFBACKUP_WEB_PASSWORD"),
                  allow_no_password=args.no_password)
            return EXIT_OK
        return args.handler(args, config)
    except (ConfigError, SourceNotFoundError) as error:
        print(f"Ошибка настроек: {error}", file=sys.stderr)
        return EXIT_USAGE
    except (ConfBackupError, OSError, sqlite3.Error) as error:
        where = f" ({config.journal_path})" if config and isinstance(error, sqlite3.Error) else ""
        print(f"Ошибка: {describe_error(error)}{where}", file=sys.stderr)
        return EXIT_FAILURE
    finally:
        os.umask(previous_umask)


def cmd_sources(args: argparse.Namespace, config: AppConfig) -> int:
    if not config.sources:
        print("Источники не настроены. Добавьте их в конфигурацию (раздел sources).")
        return EXIT_OK
    for source in config.sources:
        state = "" if source.enabled else " (отключён)"
        print(f"{source.name:<12} {source.path}{state}")
        if source.description:
            print(f"{'':<12} {source.description}")
    return EXIT_OK


def cmd_run(args: argparse.Namespace, config: AppConfig) -> int:
    results = BackupService(config).run(args.source)
    removed = 0
    for result in results:
        line = f"{MARKS[result.status]:<11}{result.source:<12}"
        if result.status == "failed":
            print(f"{line} копия не создана")
        else:
            print(f"{line} копия №{result.backup_id}, файлов: {result.files_count}, "
                  f"{format_size(result.size_bytes)}")
        for problem in result.problems:
            level = LEVEL[problem.level].upper()
            print(f"{'':<11}{level} {problem.path}: {problem.message}")
        removed += len(result.removed)
    if removed:
        print(f"Ротация: удалено старых копий: {removed}")
    if not results:
        print("Нет включённых источников.")
    return EXIT_OK if all(r.status == STATUS_OK for r in results) else EXIT_FAILURE


def cmd_list(args: argparse.Namespace, config: AppConfig) -> int:
    if args.source:
        config.source(args.source)
    backups = BackupService(config).journal.list_backups(args.source, include_deleted=args.all)
    if not backups:
        print("Копий пока нет.")
        return EXIT_OK
    print(f"{'№':>4}  {'Источник':<12} {'Создана':<19}  {'Статус':<8} {'Файлов':>6} "
          f"{'Размер':>10}  Проверка")
    for backup in backups:
        check = "удалена" if backup.deleted_at else VERIFY_STATUS[backup.verify_status]
        print(f"{backup.id:>4}  {backup.source:<12} {format_time(backup.created_at):<19}  "
              f"{RUN_STATUS[backup.status]:<8} {backup.files_count:>6} "
              f"{format_size(backup.size_bytes):>10}  {check}")
    return EXIT_OK


def cmd_show(args: argparse.Namespace, config: AppConfig) -> int:
    journal = BackupService(config).journal
    backup = journal.get_backup(args.backup_id)
    print(f"Копия №{backup.id}, источник {backup.source}, {format_time(backup.created_at)}")
    print(f"Статус: {RUN_STATUS[backup.status]}, {VERIFY_STATUS[backup.verify_status]}")
    if backup.deleted_at:
        print(f"Удалена ротацией {format_time(backup.deleted_at)}")
    if backup.archive_path:
        print(f"Архив: {backup.archive_path}")
        print(f"SHA-256: {backup.sha256}")
    for record in journal.list_files(backup.id):
        print(f"  {record.sha256[:12]}  {format_size(record.size):>10}  {record.path}")
    return EXIT_OK


def cmd_verify(args: argparse.Namespace, config: AppConfig) -> int:
    service = BackupService(config)
    ids = list(args.backup_ids)
    if args.all:
        ids = [b.id for b in reversed(service.journal.list_backups()) if b.archive_path]
    elif not ids:
        # Последняя копия с архивом: неудачный запуск не должен прятать предыдущую.
        for source in config.sources:
            backups = service.journal.list_backups(source.name)
            last = next((b for b in backups if b.archive_path), None)
            if last:
                ids.append(last.id)
    if not ids:
        print("Нечего проверять: копий нет.")
        return EXIT_OK
    failed = 0
    for backup_id in ids:
        result = service.verify(backup_id)
        if result.ok:
            print(f"[OK]       копия №{backup_id}: контрольные суммы совпадают "
                  f"(файлов: {result.files_checked})")
        else:
            failed += 1
            print(f"[ОШИБКА]   копия №{backup_id}: {VERIFY_STATUS[result.status]}")
            for error in result.errors:
                print(f"{'':<11}{error}")
    return EXIT_FAILURE if failed else EXIT_OK


def cmd_restore(args: argparse.Namespace, config: AppConfig) -> int:
    result = BackupService(config).restore(args.backup_id, Path(args.dest), args.force)
    print(f"Восстановлено файлов: {len(result.restored)} в {result.destination}")
    if result.skipped:
        print(f"Пропущено (уже существуют, заменить: --force): {', '.join(result.skipped)}")
    for error in result.errors:
        print(f"ОШИБКА {error}")
    return EXIT_FAILURE if result.errors else EXIT_OK


def cmd_rotate(args: argparse.Namespace, config: AppConfig) -> int:
    backups = BackupService(config).rotate(args.source, args.dry_run)
    if not backups:
        print("Удалять нечего.")
        return EXIT_OK
    verb = "Будет удалена" if args.dry_run else "Удалена"
    for backup in backups:
        print(f"{verb} копия №{backup.id} ({backup.source}, {format_time(backup.created_at)})")
    return EXIT_OK


def cmd_log(args: argparse.Namespace, config: AppConfig) -> int:
    events = BackupService(config).journal.list_events(args.limit, args.level)
    if not events:
        print("Журнал пуст.")
    for event in reversed(events):
        print(f"{format_time(event.ts)} {LEVEL[event.level]:<8} {ACTION[event.action]:<14} "
              f"{event.source or '-':<12} {event.message}")
    return EXIT_OK


def cmd_status(args: argparse.Namespace, config: AppConfig) -> int:
    statuses = BackupService(config).status()
    report = summary(statuses, datetime.now())
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        for item in statuses:
            detail = ""
            if item.backup_id:
                age = f"{item.age_hours}".replace(".", ",")
                record = "попытка" if item.state == "failed" else "копия"
                detail = f", {record} №{item.backup_id}, {age} ч назад"
            print(f"{item.source:<12} {STATE[item.state]}{detail}")
    return EXIT_FAILURE if report["problems"] else EXIT_OK
