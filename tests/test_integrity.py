import pytest

from confbackup.integrity import sha256_bytes, sha256_file, verify_archive, write_sidecar
from helpers import build_archive


def test_sha256_of_known_data(tmp_path):
    path = tmp_path / "x"
    path.write_bytes(b"abc")
    expected = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    assert sha256_file(path) == expected == sha256_bytes(b"abc")


def test_good_archive(tmp_path):
    archive = build_archive(tmp_path / "a.tar.gz")
    result = verify_archive(archive, sha256_file(archive))
    assert result.ok and result.files_checked == 2


def test_missing_archive(tmp_path):
    assert verify_archive(tmp_path / "no.tar.gz").status == "missing"


def test_every_changed_byte_is_detected(tmp_path):
    """AC-2: изменение любого байта обнаруживается по сумме из журнала."""
    archive = build_archive(tmp_path / "a.tar.gz")
    original, expected = archive.read_bytes(), sha256_file(archive)
    for position in range(len(original)):
        damaged = bytearray(original)
        damaged[position] ^= 0x01
        archive.write_bytes(bytes(damaged))
        assert verify_archive(archive, expected).status == "corrupted", position


def test_truncated_archive_does_not_crash(tmp_path):
    """DEF-01: раньше здесь был EOFError."""
    archive = build_archive(tmp_path / "a.tar.gz")
    data = archive.read_bytes()
    for size in (0, 10, len(data) // 2, len(data) - 1):
        archive.write_bytes(data[:size])
        assert verify_archive(archive).status == "corrupted", size


def test_sidecar_mismatch(tmp_path):
    archive = build_archive(tmp_path / "a.tar.gz")
    write_sidecar(archive, "0" * 64)
    result = verify_archive(archive)
    assert not result.ok and ".sha256" in result.errors[0]


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"manifest": {"files": [{"path": "a.conf", "sha256": "0" * 64}]}}, "a.conf"),
        ({"manifest": {"files": [{"path": "gone.conf", "sha256": "0"}]}}, "нет файла gone.conf"),
        ({"extra": [("files/evil.sh", b"rm -rf /\n")]}, "лишние"),
        ({"manifest": False}, "manifest.json"),
        ({"manifest": {"no": "files"}}, "повреждён"),
    ],
)
def test_manifest_problems(tmp_path, kwargs, message):
    result = verify_archive(build_archive(tmp_path / "a.tar.gz", **kwargs))
    assert result.status == "corrupted"
    assert any(message in error for error in result.errors), result.errors
