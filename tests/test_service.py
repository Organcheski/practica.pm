import fcntl
from unittest import mock

import pytest

from confbackup.errors import ConfBackupError, LockError, RestoreError


def test_successful_run(project):
    service = project.service()
    [result] = service.run()
    assert (result.status, result.files_count) == ("ok", 2)
    assert result.archive_path.name == "app-20261217-020000.tar.gz"
    record = service.journal.get_backup(result.backup_id)
    assert record.sha256 and record.size_bytes == result.size_bytes
    assert [f.path for f in service.journal.list_files(record.id)] == ["a.conf", "b.conf"]
    assert service.verify(result.backup_id).ok


def test_empty_source_fails_without_archive(project):
    for path in project.app.iterdir():
        path.unlink()
    service = project.service()
    [result] = service.run()
    assert result.status == "failed" and result.archive_path is None
    assert service.journal.list_events(level="ERROR")
    with pytest.raises(ConfBackupError, match="не была создана"):
        service.verify(result.backup_id)


def test_disk_full_is_recorded(project):
    with mock.patch("confbackup.service.create_archive",
                    side_effect=OSError(28, "No space left on device")):
        [result] = project.service().run()
    assert result.status == "failed"
    assert "Нет места на диске" in result.problems[-1].message


def test_failed_control_read_removes_archive(project):
    with mock.patch("confbackup.service.verify_archive") as verify:
        verify.return_value.ok = False
        verify.return_value.errors = ("мок",)
        [result] = project.service().run()
    assert result.status == "failed"
    assert not list((project.root / "backups" / "app").iterdir())


def test_rotation_after_run(project):
    service = project.service()
    for _ in range(5):
        service.run()
        project.clock.advance(days=1)
    assert [b.id for b in service.journal.list_backups("app")] == [5, 4, 3]
    assert len(list((project.root / "backups" / "app").glob("*.tar.gz"))) == 3
    with pytest.raises(ConfBackupError, match="удалена ротацией"):
        service.verify(1)


def test_runs_within_one_second_get_different_names(project):
    """DEF-06: имя удалённой ротацией копии не используется повторно."""
    project.data["rotation"]["keep_last"] = 1
    project.save()
    service = project.service()
    names = [service.run()[0].archive_path.name for _ in range(3)]
    assert len(set(names)) == 3


def test_leftover_part_is_removed(project):
    """DEF-10: временный файл прерванного запуска."""
    directory = project.root / "backups" / "app"
    directory.mkdir(parents=True)
    (directory / "app-20261216-020000.tar.gz.part").write_bytes(b"half")
    service = project.service()
    service.run()
    assert not list(directory.glob("*.part"))
    assert any("прерванного" in e.message for e in service.journal.list_events())


def test_disabled_source_runs_only_when_named(project):
    project.data["sources"][0]["enabled"] = False
    project.save()
    service = project.service()
    assert service.run() == []
    assert service.run(["app"])[0].status == "ok"


def test_second_run_is_refused_while_first_holds_lock(project):
    service = project.service()
    service.run()
    with open(project.root / "backups" / ".lock") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with pytest.raises(LockError):
            service.run()


def test_restore(project):
    service = project.service()
    service.run()
    result = service.restore(1, project.root / "restored")
    assert sorted(result.restored) == ["a.conf", "b.conf"]
    assert (project.root / "restored" / "a.conf").read_text() == "a = 1\n"


def test_damaged_copy_is_not_restored(project):
    service = project.service()
    [result] = service.run()
    result.archive_path.write_bytes(result.archive_path.read_bytes()[:-5])
    with pytest.raises(RestoreError):
        service.restore(1, project.root / "restored")
    assert service.journal.get_backup(1).verify_status == "corrupted"


def test_dry_run_keeps_files(project):
    service = project.service()
    for _ in range(3):
        service.run()
        project.clock.advance(hours=1)
    project.data["rotation"]["keep_last"] = 1
    project.save()
    assert [b.id for b in project.service().rotate(dry_run=True)] == [2, 1]
    assert len(service.journal.list_backups()) == 3
    assert [b.id for b in project.service().rotate(["app"])] == [2, 1]


def test_status_boundaries(project):
    service = project.service()
    assert service.status()[0].state == "no_backup"
    service.run()
    project.clock.advance(hours=26)
    assert service.status()[0].state == "ok"
    project.clock.advance(minutes=1)
    assert service.status()[0].state == "stale"
    service.journal.list_backups()[0].archive_path.unlink()
    assert service.status()[0].state == "missing"
