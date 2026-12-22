"""Веб-приложение: маршруты, проверка доступа и действия.

``WebApp`` получает путь и параметры запроса и возвращает ``Response`` — это
позволяет проверять страницы без сетевых соединений. Разметка — в ``views``,
HTTP-сервер — в ``server``.
"""

from __future__ import annotations

import base64
import hmac
import json
import os
import re
import secrets
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from urllib.parse import urlencode

from ..config import ConfigStore
from ..errors import BackupNotFoundError, ConfBackupError, ConfigError, SourceNotFoundError
from ..formatting import RUN_STATUS, describe_error
from ..models import AppConfig
from ..service import BackupService
from ..status import summary
from . import views

HTML = "text/html; charset=utf-8"


class _Forbidden(Exception):
    """Действие запрещено настройками."""


@dataclass
class Response:
    status: int = 200
    body: str = ""
    content_type: str = HTML
    headers: dict[str, str] = field(default_factory=dict)


class WebApp:
    def __init__(
        self,
        config_path: str | os.PathLike,
        password: str | None = None,
        clock: Callable[[], datetime] = datetime.now,
    ):
        self.store = ConfigStore(config_path)
        self.password = password
        self.csrf_token = secrets.token_urlsafe(32)
        self.forms = views.Forms(self.csrf_token)
        self._clock = clock
        number, name = r"(\d{1,12})", r"([A-Za-z0-9_-]{1,64})"
        self._get_routes = [
            (r"/", self.index_page),
            (r"/sources/new", self.new_source_page),
            (rf"/sources/{name}", self.source_page),
            (rf"/sources/{name}/edit", self.edit_source_page),
            (rf"/sources/{name}/delete", self.delete_source_page),
            (rf"/backups/{number}", self.backup_page),
            (r"/log", self.log_page),
            (r"/api/status", self.status_api),
        ]
        self._post_routes = [
            (r"/run", self.run_action),
            (r"/sources", self.create_source_action),
            (rf"/sources/{name}", self.update_source_action),
            (rf"/sources/{name}/delete", self.delete_source_action),
            (rf"/backups/{number}/verify", self.verify_action),
            (rf"/backups/{number}/restore", self.restore_action),
        ]

    # --- обработка запроса ---------------------------------------------------

    def authorized(self, header: str | None) -> bool:
        """HTTP Basic: имя любое, пароль — из CONFBACKUP_WEB_PASSWORD."""
        if not self.password:
            return True
        if not header or not header.startswith("Basic "):
            return False
        try:
            credentials = base64.b64decode(header[6:], validate=True).decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            return False
        password = credentials.partition(":")[2]
        return hmac.compare_digest(password.encode(), self.password.encode())

    def get(self, path: str, query: dict[str, str] | None = None) -> Response:
        return self._dispatch(self._get_routes, path, query or {})

    def post(self, path: str, form: dict[str, str]) -> Response:
        if not hmac.compare_digest(form.get("csrf", "").encode(), self.csrf_token.encode()):
            return self._error(403, "Форма устарела. Обновите страницу и повторите действие.")
        return self._dispatch(self._post_routes, path, form)

    def _dispatch(self, routes: list, path: str, data: dict[str, str]) -> Response:
        for pattern, handler in routes:
            match = re.fullmatch(pattern, path)
            if match:
                try:
                    return handler(*match.groups(), data)
                except (SourceNotFoundError, BackupNotFoundError) as error:
                    return self._error(404, str(error))
                except _Forbidden as error:
                    return self._error(403, str(error))
                except ConfigError as error:
                    return self._error(500, f"Ошибка настроек: {error}")
                except (ConfBackupError, OSError, sqlite3.Error) as error:
                    return self._error(500, describe_error(error))
        return self._error(404, "Страница не найдена")

    def _service(self) -> BackupService:
        return BackupService(self.store.load(), clock=self._clock)

    # --- страницы ------------------------------------------------------------

    def index_page(self, query: dict[str, str]) -> Response:
        service = self._service()
        statuses = service.status()
        last_copies = [
            service.journal.get_backup(item.backup_id) if item.backup_id else None
            for item in statuses
        ]
        body = views.index_body(service.config, statuses, last_copies, self.forms)
        return self._page("Источники", body, query)

    def source_page(self, name: str, query: dict[str, str]) -> Response:
        service = self._service()
        source = service.config.source(name)
        backups = service.journal.list_backups(name, include_deleted=True, limit=50)
        keep_last = service.config.keep_last_for(name)
        body = views.source_body(source, keep_last, backups, self.forms)
        return self._page(f"Источник {name}", body, query)

    def backup_page(self, backup_id: str, query: dict[str, str]) -> Response:
        service = self._service()
        backup = service.journal.get_backup(int(backup_id))
        files = service.journal.list_files(backup.id)
        events = service.journal.list_events(limit=100, backup_id=backup.id)
        body = views.backup_body(backup, files, events, self.forms)
        return self._page(views.backup_title(backup), body, query)

    def log_page(self, query: dict[str, str]) -> Response:
        level = query.get("level") if query.get("level") in ("INFO", "WARNING", "ERROR") else None
        events = self._service().journal.list_events(limit=200, level=level)
        return self._page("Журнал", views.log_body(events, level), query)

    def status_api(self, query: dict[str, str]) -> Response:
        statuses = self._service().status()
        body = json.dumps(summary(statuses, self._clock()), ensure_ascii=False, indent=2)
        return Response(200, body, "application/json; charset=utf-8")

    # --- источники -----------------------------------------------------------

    def new_source_page(self, query: dict[str, str]) -> Response:
        self._require_editable()
        return self._source_form("Новый источник", "/sources", {"enabled": "on"})

    def edit_source_page(self, name: str, query: dict[str, str]) -> Response:
        self._require_editable()
        raw = self.store.raw_source(name)
        values = {
            "name": raw.get("name", ""),
            "path": raw.get("path", ""),
            "description": raw.get("description", ""),
            "include": ", ".join(raw.get("include", ["*"])),
            "exclude": ", ".join(raw.get("exclude", [])),
            "keep_last": str(raw.get("keep_last") or ""),
            "enabled": "on" if raw.get("enabled", True) else "",
        }
        return self._source_form(f"Изменение источника {name}", f"/sources/{name}", values, name)

    def create_source_action(self, form: dict[str, str]) -> Response:
        self._require_editable()
        try:
            data = _source_from_form(form)
            self.store.add_source(data)
        except ConfigError as error:
            return self._source_form("Новый источник", "/sources", form, error=str(error))
        return _redirect(f"/sources/{data['name']}", "Источник добавлен")

    def update_source_action(self, name: str, form: dict[str, str]) -> Response:
        self._require_editable()
        try:
            data = _source_from_form({**form, "name": name})
            self.store.update_source(name, data)
        except ConfigError as error:
            title = f"Изменение источника {name}"
            return self._source_form(title, f"/sources/{name}", form, name, str(error))
        return _redirect(f"/sources/{name}", "Изменения сохранены")

    def delete_source_page(self, name: str, query: dict[str, str]) -> Response:
        self._require_editable().source(name)
        return self._page("Удаление источника", views.delete_body(name, self.forms), query)

    def delete_source_action(self, name: str, form: dict[str, str]) -> Response:
        self._require_editable()
        self.store.remove_source(name)
        return _redirect("/", f"Источник {name} удалён из конфигурации")

    def _require_editable(self) -> AppConfig:
        config = self.store.load()
        # Без ограничения каталогов веб позволил бы скопировать любой файл сервера.
        if not config.allowed_source_roots:
            raise _Forbidden("Редактирование через веб доступно, только если в настройках "
                             "задан allowed_source_roots")
        return config

    def _source_form(
        self,
        title: str,
        action: str,
        values: dict[str, str],
        name: str | None = None,
        error: str | None = None,
    ) -> Response:
        body = views.source_form_body(title, action, values, self.forms, name, error)
        return self._page(title, body, {}, status=400 if error else 200)

    # --- действия ------------------------------------------------------------

    def run_action(self, form: dict[str, str]) -> Response:
        source = form.get("source")
        back = form.get("back", "/")
        if not re.fullmatch(r"/(sources/[A-Za-z0-9_-]+)?", back):
            back = "/"
        try:
            results = self._service().run([source] if source else None)
        except ConfBackupError as error:
            if isinstance(error, (ConfigError, SourceNotFoundError)):
                raise
            return _redirect(back, str(error), "error")
        parts = [f"{r.source}: {RUN_STATUS[r.status]}" for r in results]
        kind = "ok" if results and all(r.status == "ok" for r in results) else "error"
        message = "Копирование выполнено. " + "; ".join(parts) if parts else "Нечего копировать"
        return _redirect(back, message, kind)

    def verify_action(self, backup_id: str, form: dict[str, str]) -> Response:
        target = f"/backups/{backup_id}"
        try:
            result = self._service().verify(int(backup_id))
        except BackupNotFoundError:
            raise
        except ConfBackupError as error:
            return _redirect(target, str(error), "error")
        if result.ok:
            return _redirect(target, f"Контрольные суммы совпадают, файлов: {result.files_checked}")
        return _redirect(target, "; ".join(result.errors), "error")

    def restore_action(self, backup_id: str, form: dict[str, str]) -> Response:
        service = self._service()
        backup = service.journal.get_backup(int(backup_id))
        stamp = self._clock().strftime("%Y%m%d-%H%M%S")
        destination = service.config.backup_dir / "restore" / f"{backup.source}-{backup.id}-{stamp}"
        target = f"/backups/{backup_id}"
        try:
            result = service.restore(backup.id, destination)
        except ConfBackupError as error:
            return _redirect(target, str(error), "error")
        message = f"Восстановлено файлов: {len(result.restored)} в {result.destination}"
        if result.errors:
            return _redirect(target, message + "; " + "; ".join(result.errors), "error")
        return _redirect(target, message)

    # --- вывод ---------------------------------------------------------------

    def _page(
        self, title: str, body: str, query: dict[str, str], status: int = 200
    ) -> Response:
        document = views.page(title, body, query.get("msg", ""), query.get("kind", "ok"))
        return Response(status, document)

    def _error(self, status: int, message: str) -> Response:
        title = f"Ошибка {status}"
        return self._page(title, views.error_body(status, message), {}, status)


def _redirect(path: str, message: str, kind: str = "ok") -> Response:
    location = f"{path}?{urlencode({'msg': message, 'kind': kind})}"
    return Response(303, "", headers={"Location": location})


def _source_from_form(form: dict[str, str]) -> dict:
    """Поля формы → объект источника конфигурации (проверяется при сохранении)."""
    data: dict = {"name": form.get("name", "").strip(), "path": form.get("path", "").strip()}
    if description := form.get("description", "").strip():
        data["description"] = description
    include = _split(form.get("include", ""))
    if include and include != ["*"]:
        data["include"] = include
    if exclude := _split(form.get("exclude", "")):
        data["exclude"] = exclude
    if keep := form.get("keep_last", "").strip():
        if not keep.isdigit():
            raise ConfigError("Хранить копий: ожидается целое число не меньше 1")
        data["keep_last"] = int(keep)
    if not form.get("enabled"):
        data["enabled"] = False
    return data


def _split(value: str) -> list[str]:
    return [item.strip() for item in value.replace("\n", ",").split(",") if item.strip()]
