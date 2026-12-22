import builtins
import tarfile
from datetime import datetime
from unittest import mock

import pytest

from confbackup import archiver
from confbackup.errors import EmptySourceError
from confbackup.models import SourceConfig

CREATED = datetime(2026, 12, 17, 2, 0)


def names(result):
    return sorted(item.relative for item in result.files)


@pytest.fixture
def source(tmp_path):
    root = tmp_path / "svc"
    (root / "conf.d").mkdir(parents=True)
    (root / "cache").mkdir()
    for name in ("main.conf", "conf.d/site.conf", "cache/tmp.conf", "main.conf.bak", "notes.txt"):
        (root / name).write_text(name)
    return SourceConfig("svc", root)


@pytest.mark.parametrize(
    ("include", "exclude", "expected"),
    [
        (("*",), (), ["cache/tmp.conf", "conf.d/site.conf", "main.conf", "main.conf.bak",
                      "notes.txt"]),
        (("*.conf",), ("cache",), ["conf.d/site.conf", "main.conf"]),
        (("conf.d/*",), (), ["conf.d/site.conf"]),
        (("*",), ("*.bak", "*.txt", "cache/*"), ["conf.d/site.conf", "main.conf"]),
    ],
)
def test_masks(source, include, exclude, expected):
    source = SourceConfig("svc", source.path, include, exclude)
    assert names(archiver.collect_files(source, 1024)) == expected


def test_size_limit_boundary(tmp_path):
    (tmp_path / "exact").write_bytes(b"x" * 100)
    (tmp_path / "over").write_bytes(b"x" * 101)
    result = archiver.collect_files(SourceConfig("s", tmp_path), 100)
    assert names(result) == ["exact"]
    assert [(p.path, p.level) for p in result.problems] == [("over", "WARNING")]


def test_links(tmp_path, source):
    (tmp_path / "secret").write_text("secret")
    (source.path / "outside").symlink_to(tmp_path / "secret")
    (source.path / "inside.conf").symlink_to("main.conf")
    (source.path / "broken").symlink_to("nowhere")
    (source.path / "loop").symlink_to("loop")
    result = archiver.collect_files(source, 1024)
    assert "inside.conf" in names(result) and "outside" not in names(result)
    assert sorted(p.path for p in result.problems) == ["broken", "loop", "outside"]


def test_single_file_source(tmp_path):
    (tmp_path / "app.ini").write_text("x")
    result = archiver.collect_files(SourceConfig("one", tmp_path / "app.ini"), 10)
    assert names(result) == ["app.ini"]


def test_missing_source(tmp_path):
    result = archiver.collect_files(SourceConfig("none", tmp_path / "none"), 10)
    assert result.files == () and result.problems[0].level == "ERROR"


def test_read_error_is_reported_and_other_files_are_archived(tmp_path, source):
    """Ошибка чтения имитируется mock-объектом: тест работает и под root."""
    real_open = builtins.open

    def fake_open(path, *args, **kwargs):
        if str(path).endswith("site.conf"):
            raise PermissionError(13, "Permission denied", str(path))
        return real_open(path, *args, **kwargs)

    files = archiver.collect_files(source, 1024).files
    with mock.patch("builtins.open", side_effect=fake_open):
        result = archiver.create_archive(source, files, tmp_path / "a.tar.gz", CREATED)
    assert [p.path for p in result.problems] == ["conf.d/site.conf"]
    assert "Нет доступа" in result.problems[0].message
    with tarfile.open(tmp_path / "a.tar.gz") as tar:
        assert "files/main.conf" in tar.getnames()
        assert "files/conf.d/site.conf" not in tar.getnames()


def test_disk_error_leaves_no_archive(tmp_path, source):
    files = archiver.collect_files(source, 1024).files
    target = tmp_path / "out" / "a.tar.gz"
    target.parent.mkdir()
    no_space = OSError(28, "No space left on device")
    with mock.patch.object(tarfile.TarFile, "addfile", side_effect=no_space), \
            pytest.raises(OSError):
        archiver.create_archive(source, files, target, CREATED)
    assert list(target.parent.iterdir()) == []


def test_nothing_readable(tmp_path, source):
    files = archiver.collect_files(source, 1024).files
    with mock.patch("builtins.open", side_effect=PermissionError(13, "denied")), \
            pytest.raises(EmptySourceError) as error:
        archiver.create_archive(source, files, tmp_path / "a.tar.gz", CREATED)
    assert len(error.value.problems) == len(files)
    assert not (tmp_path / "a.tar.gz").exists()
