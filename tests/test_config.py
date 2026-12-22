import json

import pytest

from confbackup.config import ConfigStore, load_config, parse_config
from confbackup.errors import ConfigError, SourceNotFoundError


def test_relative_paths_are_resolved_from_config_dir(project):
    config = project.config()
    assert config.backup_dir == project.root / "backups"
    assert config.journal_path == project.root / "backups" / "journal.db"
    assert config.source("app").path == project.app


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"rotation": {"keep_last": 0}}, "keep_last"),
        ({"rotation": {"keep_last": True}}, "keep_last"),
        ({"rotation": {"max_age_days": -1}}, "max_age_days"),
        ({"stale_after_hours": 0}, "stale_after_hours"),
        ({"max_file_size_mb": "10"}, "max_file_size_mb"),
        ({"log_level": "LOUD"}, "log_level"),
        ({"retention": 5}, "Неизвестные параметры"),
        ({"sources": {}}, "sources"),
        ({"sources": [{"name": "bad name", "path": "src/app"}]}, "имя источника"),
        ({"sources": [{"name": "app", "path": ""}]}, "path"),
        ({"sources": [{"name": "app", "path": "src/app"}] * 2}, "повторяется"),
        ({"sources": [{"name": "etc", "path": "/etc"}]}, "allowed_source_roots"),
        ({"backup_dir": "src/app/backups"}, "вложены"),
        ({"backup_dir": "src"}, "вложены"),
    ],
)
def test_invalid_values_are_rejected(project, change, message):
    project.data.update(change)
    with pytest.raises(ConfigError, match=message):
        parse_config(project.data, project.root)


@pytest.mark.parametrize("text", ["{ not json", "[1, 2]"])
def test_broken_file(tmp_path, text):
    path = tmp_path / "c.json"
    path.write_text(text)
    with pytest.raises(ConfigError):
        load_config(path)


def test_missing_file(tmp_path):
    with pytest.raises(ConfigError, match="не найден"):
        load_config(tmp_path / "nope.json")


def test_keep_last_of_source_overrides_common(project):
    project.data["sources"][0]["keep_last"] = 9
    project.save()
    config = project.config()
    assert config.keep_last_for("app") == 9
    assert config.keep_last_for("other") == 3


def test_store_edits_sources(project):
    store = ConfigStore(project.config_path)
    (project.root / "src" / "new").mkdir()
    store.add_source({"name": "new", "path": "src/new"})
    store.update_source("new", {"name": "new", "path": "src/new", "enabled": False})
    assert store.load().source("new").enabled is False
    store.remove_source("new")
    with pytest.raises(SourceNotFoundError):
        store.load().source("new")


def test_store_keeps_file_when_change_is_invalid(project):
    before = project.config_path.read_text()
    with pytest.raises(ConfigError):
        ConfigStore(project.config_path).add_source({"name": "etc", "path": "/etc"})
    assert project.config_path.read_text() == before
    assert json.loads(before)["sources"][0]["name"] == "app"
