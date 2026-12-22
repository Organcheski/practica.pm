"""Веб-интерфейс: приложение (``app``), разметка (``views``) и сервер (``server``)."""

from .app import Response, WebApp
from .server import RequestHandler, serve

__all__ = ["RequestHandler", "Response", "WebApp", "serve"]
