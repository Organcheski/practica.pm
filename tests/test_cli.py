import json

import pytest

from confbackup.cli import find_config, main
from confbackup.errors import ConfigError
from confbackup.web import WebApp


def run(project, *args):
    return main([*args, "--config", str(project.config_path)])


def test_commands_and_exit_codes(project, capsys):
    assert run(project, "sources") == 0
    assert run(project, "list") == 0 and "Копий пока нет" in capsys.readouterr().out
    assert run(project, "run") == 0
    assert run(project, "list") == 0
    assert run(project, "show", "1") == 0
    assert run(project, "verify") == 0
    assert run(project, "verify", "--all") == 0
    assert run(project, "restore", "1", "--dest", str(project.root / "r")) == 0
    assert run(project, "rotate", "--dry-run") == 0
    assert run(project, "log", "--limit", "5") == 0
    output = capsys.readouterr().out
    assert "[OK]" in output and "копирование" in output


@pytest.mark.parametrize(
    ("args", "code"),
    [(("run", "-s", "nope"), 2), (("list", "-s", "nope"), 2), (("show", "7"), 1),
     (("verify", "7"), 1)],
)
def test_errors(project, capsys, args, code):
    assert run(project, *args) == code
    assert "Ошибка" in capsys.readouterr().err


def test_status_json(project, capsys):
    assert run(project, "status") == 1
    capsys.readouterr()
    run(project, "run")
    capsys.readouterr()
    assert run(project, "status", "--json") == 0
    report = json.loads(capsys.readouterr().out)
    assert report["state"] == "ok" and report["sources"][0]["source"] == "app"


def test_failed_attempt_is_not_called_a_copy(project, capsys):
    """DEF-12."""
    for path in project.app.iterdir():
        path.unlink()
    assert run(project, "run") == 1
    capsys.readouterr()
    assert run(project, "status") == 1
    assert "ошибка копирования, попытка №1" in capsys.readouterr().out
    app = WebApp(project.config_path)
    assert "попытка №1" in app.get("/").body
    assert "<h1>Неудачная попытка №1</h1>" in app.get("/backups/1").body


def test_partial_run_returns_1(project, capsys):
    (project.app / "link.conf").symlink_to("/etc/hostname")
    assert run(project, "run") == 0  # предупреждение — не ошибка
    (project.app / "a.conf").chmod(0)
    try:
        code = run(project, "run")
    finally:
        (project.app / "a.conf").chmod(0o644)
    if code == 0:
        pytest.skip("под root права не ограничивают чтение")
    assert code == 1 and "ЧАСТИЧНО" in capsys.readouterr().out


def test_verify_checks_last_created_copy_after_failed_run(project, capsys):
    """DEF-07."""
    run(project, "run")
    for path in project.app.iterdir():
        path.unlink()
    assert run(project, "run") == 1
    capsys.readouterr()
    assert run(project, "verify") == 0
    assert "копия №1" in capsys.readouterr().out


def test_no_command_and_version(capsys):
    assert main([]) == 2
    with pytest.raises(SystemExit) as exit_info:
        main(["--version"])
    assert exit_info.value.code == 0 and "1.0.0" in capsys.readouterr().out


def test_config_search(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("CONFBACKUP_CONFIG", raising=False)
    monkeypatch.setattr("confbackup.cli.DEFAULT_CONFIGS", ("confbackup.json",))
    with pytest.raises(ConfigError):
        find_config(None)
    (tmp_path / "confbackup.json").write_text("{}")
    assert find_config(None).name == "confbackup.json"
    monkeypatch.setenv("CONFBACKUP_CONFIG", "env.json")
    assert find_config(None).name == "env.json"
    assert find_config("x.json").name == "x.json"
