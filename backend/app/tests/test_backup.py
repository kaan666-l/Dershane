"""The encrypted backup file and the upkeep around it. The full drill with two PostgreSQL servers is deploy/recovery.md."""
import io
import json
import runpy
import tarfile
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

backup = SimpleNamespace(**runpy.run_path(str(Path(__file__).parents[3] / "deploy" / "backup.py")))
KEY = X25519PrivateKey.generate()
STEP = backup.CHUNK + 16


def sealed(data, key=KEY):
    output = io.BytesIO()
    sealer = backup.Sealer(output, key.public_key())
    for start in range(0, len(data), 700_001):
        sealer.write(data[start:start + 700_001])
    sealer.close()
    return output.getvalue()


def opened(data, key=KEY):
    opener, parts = backup.Opener(io.BytesIO(data), key), []
    while part := opener.read(300_007):
        parts.append(part)
    return b"".join(parts)


@pytest.mark.parametrize("size", [0, 1, backup.CHUNK - 1, backup.CHUNK, backup.CHUNK + 1, 3 * backup.CHUNK])
def test_every_length_comes_back(size):
    data = (b"Ogrenci" * (size // 7 + 1))[:size]
    first, second = sealed(data), sealed(data)
    assert opened(first) == opened(second) == data
    assert first != second and b"Ogrenci" not in first


def test_damage_is_never_returned_as_content():
    data = sealed(b"a" * backup.CHUNK + b"b" * backup.CHUNK + b"c")
    head, one, two = len(data) - 2 * STEP - 17, data[-2 * STEP - 17:-STEP - 17], data[-STEP - 17:-17]
    start, end = data[:head], data[-17:]
    changed = bytearray(data)
    changed[head + 5] ^= 1
    for broken in (bytes(changed), start + two + one + end, start + one + end, start + one + two, start + one, data[:-1],
                   data + b"x", start):
        with pytest.raises(backup.Failed, match="bozuk|anahtar"):
            opened(broken)
    with pytest.raises(backup.Failed, match="anahtar"):
        opened(data, X25519PrivateKey.generate())
    for other in (b"", b"PGDMP", data[1:]):
        with pytest.raises(backup.Failed, match="yedek değil"):
            opened(other)


def test_archive_holds_files_once_and_follows_no_links(tmp_path):
    root, output, done = tmp_path / "uploads", io.BytesIO(), {}
    (root / "a" / "logos").mkdir(parents=True)
    (root / "a" / "one").write_bytes(b"1")
    (root / "a" / "logos" / "x.png").write_bytes(b"22")
    with tarfile.open(mode="w|", fileobj=output) as archive:
        backup.add_files(archive, root, done)
        (root / "a" / "two").write_bytes(b"333")  # Uploaded while the database was being read.
        backup.add_files(archive, root, done)
    output.seek(0)
    with tarfile.open(fileobj=output) as archive:
        assert [(entry.name, entry.size) for entry in archive] == [
            ("files/a/logos/x.png", 2), ("files/a/one", 1), ("files/a/two", 3)]
    assert done == {"a/one": 1, "a/logos/x.png": 2, "a/two": 3}


def test_old_backups_go_but_the_newest_stay(tmp_path):
    names = ["20260101-030000", "20260102-030000", "20260301-030000", "20260302-030000", "20260401-030000"]
    for name in names:
        (tmp_path / (name + backup.SUFFIX)).touch()
    (tmp_path / "notlar.txt").touch()
    (tmp_path / ("kopya" + backup.SUFFIX)).touch()

    def left():
        return [path.name.removesuffix(backup.SUFFIX) for path in sorted(tmp_path.glob("2*"))]

    assert backup.prune(tmp_path, 35, datetime(2026, 4, 2, tzinfo=timezone.utc)) == 2 and left() == names[2:]
    assert backup.prune(tmp_path, 35, datetime(2027, 1, 1, tzinfo=timezone.utc)) == 0 and left() == names[2:]
    assert (tmp_path / "notlar.txt").exists() and (tmp_path / ("kopya" + backup.SUFFIX)).exists()


def test_failure_is_reported_and_keeps_the_last_success(tmp_path):
    target, second = tmp_path / "yedek", tmp_path / "ikinci"
    target.mkdir()
    second.mkdir()
    options = SimpleNamespace(files=tmp_path / "yok", to=[target, second], public=tmp_path / "yok.pub", keep_days=35)
    with pytest.raises(backup.Failed, match="Disk bağlı değil"):
        backup.take(options)
    assert list(target.iterdir()) == []  # A folder that nobody prepared stays untouched.
    (target / backup.TARGET).touch()
    backup.report(target, last_success="2026-01-01T03:00:00+00:00", error=None)
    for problem in ("Yükleme klasörü", "İkinci konumda"):
        with pytest.raises(backup.Failed, match=problem):
            backup.take(options)
        status = json.loads((target / "status.json").read_text(encoding="utf-8"))
        assert problem in status["error"] and status["last_success"] == "2026-01-01T03:00:00+00:00"
        options.files = tmp_path
    (second / backup.TARGET).touch()
    with pytest.raises(FileNotFoundError):
        backup.take(options)
    assert json.loads((target / "status.json").read_text(encoding="utf-8"))["error"] == "FileNotFoundError"


def test_key_files_are_never_overwritten(tmp_path, capsys):
    backup.keys(SimpleNamespace(folder=tmp_path / "anahtar"))
    private = (tmp_path / "anahtar" / "dershane-yedek.key").read_bytes()
    with pytest.raises(FileExistsError):
        backup.keys(SimpleNamespace(folder=tmp_path / "anahtar"))
    assert (tmp_path / "anahtar" / "dershane-yedek.key").read_bytes() == private
    assert b"PRIVATE" in private and "PRIVATE" not in capsys.readouterr().out
