"""HTTP-сервер веб-интерфейса на стандартном ``http.server``."""

from __future__ import annotations

import ipaddress
import logging
import os
from collections.abc import Callable
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, unquote, urlsplit

from ..errors import ConfigError
from ..logs import LOGGER_NAME
from .app import Response, WebApp

logger = logging.getLogger(LOGGER_NAME)

MAX_BODY = 64 * 1024


class RequestHandler(BaseHTTPRequestHandler):
    server_version = "confbackup"
    sys_version = ""

    def __init__(self, *args, app: WebApp, **kwargs):
        self.app = app
        super().__init__(*args, **kwargs)

    def do_GET(self) -> None:
        url = urlsplit(self.path)
        self._respond(lambda: self.app.get(unquote(url.path), dict(parse_qsl(url.query))))

    do_HEAD = do_GET

    def do_POST(self) -> None:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = -1
        if not 0 <= length <= MAX_BODY:
            self._send(Response(413, "Слишком большой запрос", "text/plain; charset=utf-8"))
            return
        form = dict(parse_qsl(self.rfile.read(length).decode("utf-8", "replace")))
        url = urlsplit(self.path)
        self._respond(lambda: self.app.post(unquote(url.path), form))

    def _respond(self, action: Callable[[], Response]) -> None:
        if not self.app.authorized(self.headers.get("Authorization")):
            challenge = {"WWW-Authenticate": 'Basic realm="confbackup", charset="UTF-8"'}
            self._send(Response(401, "Требуется пароль", "text/plain; charset=utf-8", challenge))
            return
        try:
            response = action()
        except Exception:  # сервер не должен отвечать обрывом соединения
            logger.exception("Ошибка обработки запроса %s", self.path)
            response = Response(500, "Внутренняя ошибка, подробности в логе",
                                "text/plain; charset=utf-8")
        self._send(response)

    def _send(self, response: Response) -> None:
        body = response.body.encode("utf-8")
        self.send_response(response.status)
        self.send_header("Content-Type", response.content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        for name, value in response.headers.items():
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def log_message(self, format: str, *args) -> None:
        logger.debug("web %s %s", self.address_string(), format % args)


def _is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def serve(
    config_path: str | os.PathLike,
    host: str = "127.0.0.1",
    port: int = 8080,
    password: str | None = None,
    allow_no_password: bool = False,
) -> None:
    if not password and not allow_no_password and not _is_loopback(host):
        raise ConfigError(
            "для доступа не только с localhost задайте пароль в CONFBACKUP_WEB_PASSWORD"
        )
    app = WebApp(config_path, password)
    server = ThreadingHTTPServer((host, port), partial(RequestHandler, app=app))
    print(f"Веб-интерфейс: http://{host}:{port}/", flush=True)
    logger.info("Веб-интерфейс запущен на %s:%s", host, port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
