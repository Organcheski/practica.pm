"""Общие фикстуры модульных тестов."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from confbackup.config import load_config
from confbackup.service import BackupService


class Clock:
    """Управляемые часы вместо datetime.now."""

    def __init__(self, start: datetime = datetime(2026, 12, 17, 2, 0, 0)):
        self.now = start

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta) -> None:
        self.now += timedelta(**delta)


class Project:
    def __init__(self, root: Path):
        self.root = root
        self.app = root / "src" / "app"
        self.app.mkdir(parents=True)
        (self.app / "a.conf").write_text("a = 1\n")
        (self.app / "b.conf").write_text("b = 2\n")
        self.config_path = root / "config.json"
        self.data: dict = {
            "backup_dir": "backups",
            "log_file": "confbackup.log",
            "rotation": {"keep_last": 3},
            "allowed_source_roots": ["src"],
            "sources": [{"name": "app", "path": "src/app"}],
        }
        self.clock = Clock()
        self.save()

    def save(self) -> None:
        self.config_path.write_text(json.dumps(self.data), encoding="utf-8")

    def config(self):
        return load_config(self.config_path)

    def service(self) -> BackupService:
        return BackupService(self.config(), clock=self.clock)


@pytest.fixture
def project(tmp_path: Path) -> Project:
    return Project(tmp_path)
