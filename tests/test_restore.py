import json

import pytest

from confbackup.errors import RestoreError
from confbackup.integrity import sha256_bytes
from confbackup.restore import restore_archive
from helpers import build_archive


def archive_with(tmp_path, name: str, data: bytes = b"data"):
    manifest = {"files": [{"path": name, "sha256": sha256_bytes(data), "mode": 0o640}]}
    return build_archive(tmp_path / "a.tar.gz", files={name: data}, manifest=manifest)


@pytest.mark.parametrize("name", ["../escape", "/etc/passwd", "a/../../escape"])
def test_path_outside_destination_is_refused(tmp_path, name):
    archive = archive_with(tmp_path, name)
    with pytest.raises(RestoreError, match="Небезопасный путь"):
        restore_archive(archive, tmp_path / "out")
    assert not (tmp_path / "escape").exists()


def test_directory_link_in_destination_cannot_lead_outside(tmp_path):
    (tmp_path / "elsewhere").mkdir()
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "sub").symlink_to(tmp_path / "elsewhere")
    with pytest.raises(RestoreError, match="за пределы"):
        restore_archive(archive_with(tmp_path, "sub/x"), tmp_path / "out")
    assert not (tmp_path / "elsewhere" / "x").exists()


def test_overwrite_replaces_link_and_not_its_target(tmp_path):
    (tmp_path / "victim").write_text("keep")
    out = tmp_path / "out"
    out.mkdir()
    (out / "x").symlink_to(tmp_path / "victim")
    archive = archive_with(tmp_path, "x", b"new")
    assert restore_archive(archive, out).skipped == ("x",)
    result = restore_archive(archive, out, overwrite=True)
    assert result.restored == ("x",)
    assert (tmp_path / "victim").read_text() == "keep"
    assert not (out / "x").is_symlink() and (out / "x").read_bytes() == b"new"
    assert (out / "x").stat().st_mode & 0o777 == 0o640


def test_wrong_checksum_is_not_written(tmp_path):
    manifest = {"files": [{"path": "x", "sha256": "0" * 64}]}
    archive = build_archive(tmp_path / "a.tar.gz", files={"x": b"data"}, manifest=manifest)
    result = restore_archive(archive, tmp_path / "out")
    assert result.errors and not (tmp_path / "out" / "x").exists()


def test_broken_archive(tmp_path):
    (tmp_path / "a.tar.gz").write_bytes(b"not a gzip")
    with pytest.raises(RestoreError):
        restore_archive(tmp_path / "a.tar.gz", tmp_path / "out")


def test_destination_is_a_file(tmp_path):
    (tmp_path / "file").write_text("x")
    with pytest.raises(RestoreError, match="не каталог"):
        restore_archive(archive_with(tmp_path, "x"), tmp_path / "file")


def test_manifest_without_files_key(tmp_path):
    archive = build_archive(tmp_path / "a.tar.gz", manifest=json.loads('{"x": 1}'))
    with pytest.raises(RestoreError):
        restore_archive(archive, tmp_path / "out")
