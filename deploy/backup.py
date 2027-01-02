"""Encrypted backup of the database and the private files while the site keeps running. See deploy/recovery.md.

    python backup.py keys   FOLDER                                      once, on the computer that will keep the private key
    python backup.py take   --files UPLOADS --to FOLDER [--to SECOND] --public KEY.pub [--keep-days 35]
    python backup.py erased --to FOLDER [--to SECOND]                   keeps the list of erased people up to date
    python backup.py verify --from FOLDER_OR_FILE --private KEY.key     restores into a new temporary database and compares
    python backup.py open   --from FILE --private KEY.key --to EMPTY_FOLDER

The server holds only the public key, so whoever takes the server cannot read its older backups. The connection comes
from the usual PostgreSQL variables (PGHOST, PGUSER, PGDATABASE, PGPASSFILE). No password appears on a command line.
Needs psql, pg_dump and pg_restore 17 and the package `cryptography`. Nothing here imports the application.
"""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from uuid import uuid4

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

MAGIC = b"DERSHANE-BACKUP-1\n"
CHUNK = 1024 ** 2
SUFFIX = ".dershane-yedek"
ALWAYS_KEPT = 3
# The operator puts an empty file with this name into each target once. Without it a disk or network folder that is not
# mounted would look like an empty folder, and every copy would silently land on the server's own disk.
TARGET = "dershane-yedek-hedefi"
# Whose data was erased, when, and which parts. Ids only. An older backup still holds these people, so the list stays
# outside the backups and is applied after a restore, see backend/app/reapply_erasures.py.
ERASED_LIST = "silinenler.jsonl"
ERASED = """
SELECT json_build_object('id', id, 'tenant', tenant_id, 'person', subject_id, 'actor', actor_id, 'parts', detail, 'at', created_at)
FROM public.security_events WHERE kind = 'data_erased' ORDER BY created_at, id;"""
SETTINGS = "SET timezone='UTC'; SET datestyle='ISO, YMD'; SET intervalstyle='postgres'; SET extra_float_digits=1; SET bytea_output='hex';"
# One line per table: the number of rows and the sum of a digest of every row. Request counters are not backed up.
SUMMARY = """
SELECT coalesce(json_object_agg(relname, json_build_array((xpath('/row/n/text()', x))[1]::text, (xpath('/row/h/text()', x))[1]::text)), '{}')
FROM (SELECT relname, query_to_xml(format(
        'SELECT count(*) AS n, coalesce(sum(hashtextextended(t::text, 0)::numeric), 0) AS h FROM public.%I t', relname), false, true, '') AS x
      FROM pg_class WHERE relnamespace='public'::regnamespace AND relkind='r' AND relpersistence='p') s;"""
# Every file that a row points to, as its path below the upload folder, with its size when the row knows it.
REFERENCES = """
SELECT coalesce(json_object_agg(path, size), '{}') FROM (
  SELECT replace(tenant_id::text, '-', '') || '/' || replace(file_id::text, '-', '') AS path, file_size AS size
    FROM homeworks WHERE file_id IS NOT NULL
  UNION ALL SELECT replace(tenant_id::text, '-', '') || '/' || replace(file_id::text, '-', ''), file_size
    FROM homework_submissions WHERE file_id IS NOT NULL
  UNION ALL SELECT replace(id::text, '-', '') || '/logos/' || logo_url, NULL
    FROM tenants WHERE logo_url ~ '^[0-9a-f]{32}[.][a-z]+$') f;"""
PROTECTION = """
SELECT json_build_object(
  'satır güvenliği', (SELECT bool_and(relrowsecurity AND relforcerowsecurity) FROM pg_class
     WHERE relnamespace='public'::regnamespace AND relkind IN ('r', 'p') AND relname <> 'alembic_version'),
  'uygulama rolü kısıtlı', (SELECT count(*) = 2 AND NOT bool_or(rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb)
     FROM pg_roles WHERE rolname IN ('dershane_app', 'dershane_lookup')),
  'uygulama tablo sahibi değil', (SELECT NOT EXISTS (SELECT FROM pg_tables WHERE tableowner='dershane_app')),
  'sürüm tablosu kapalı', (SELECT NOT has_table_privilege('dershane_app', 'public.alembic_version', 'SELECT, INSERT, UPDATE, DELETE')),
  'giriş işlevleri', (SELECT count(*) = 3 AND bool_and(prosecdef AND proowner='dershane_lookup'::regrole
     AND has_function_privilege('dershane_app', oid, 'EXECUTE') AND NOT has_function_privilege('public', oid, 'EXECUTE'))
     FROM pg_proc WHERE pronamespace='public'::regnamespace AND proname IN ('login_tenants', 'tenant_for_host', 'search_institutions')));"""


class Failed(Exception):
    """A sentence for the person who runs the backup. It never holds data, passwords or addresses."""


# ---- The encrypted file: a fresh key for each backup, then numbered chunks. The last one is marked, so a cut is noticed.

def file_key(shared, sender, receiver):
    return AESGCM(HKDF(hashes.SHA256(), 32, salt=sender + receiver, info=MAGIC).derive(shared))


def raw(public):
    return public.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def nonce(number, last):
    return number.to_bytes(11) + bytes([last])


class Sealer:
    """Encrypts everything written to it and remembers the digest of the resulting file."""

    def __init__(self, output, receiver: X25519PublicKey):
        once = X25519PrivateKey.generate()
        sender = raw(once.public_key())
        self.output, self.digest, self.waiting, self.number = output, hashlib.sha256(), bytearray(), 0
        self.key = file_key(once.exchange(receiver), sender, raw(receiver))
        self.store(MAGIC + sender)

    def store(self, data):
        self.digest.update(data)
        self.output.write(data)

    def write(self, data):
        self.waiting += data
        while len(self.waiting) > CHUNK:  # One byte more than a chunk, so the last chunk is never sent unmarked.
            self.send(bytes(self.waiting[:CHUNK]), False)
            del self.waiting[:CHUNK]
        return len(data)

    def send(self, chunk, last):
        self.store(self.key.encrypt(nonce(self.number, last), chunk, MAGIC))
        self.number += 1

    def close(self):
        self.send(bytes(self.waiting), True)


class Opener:
    """Reads a sealed file. Nothing that was changed, reordered or cut is ever returned."""

    def __init__(self, source, private: X25519PrivateKey):
        head = source.read(len(MAGIC) + 32)
        if len(head) != len(MAGIC) + 32 or not head.startswith(MAGIC):
            raise Failed("Bu dosya bir yedek değil.")
        sender = head[len(MAGIC):]
        self.key = file_key(private.exchange(X25519PublicKey.from_public_bytes(sender)), sender, raw(private.public_key()))
        self.source, self.number, self.ready, self.next = source, 0, b"", source.read(CHUNK + 16)

    def read(self, size):
        while len(self.ready) < size and self.next is not None:
            chunk, following = self.next, self.source.read(CHUNK + 16)
            try:
                self.ready += self.key.decrypt(nonce(self.number, not following), chunk, MAGIC)
            except InvalidTag:
                raise Failed("Yedek açılamadı: anahtar yanlış, dosya bozuk veya eksik.") from None
            self.number, self.next = self.number + 1, following or None
        result, self.ready = self.ready[:size], self.ready[size:]
        return result


# ---- PostgreSQL

def run(*command, say):
    """Run one PostgreSQL program. Its own explanation goes to the log of this script only."""
    done = subprocess.run(command, capture_output=True)
    if done.returncode:
        sys.stderr.write(done.stderr.decode(errors="replace"))
        raise Failed(say)
    return done.stdout


class Session:
    """One psql connection that stays open, because the snapshot lives as long as its transaction."""
    PROBLEM = "Veritabanına bağlanılamadı veya sorgu tamamlanamadı."

    def __init__(self, database=None):
        self.psql = subprocess.Popen(["psql", "-X", "-qAt", "-v", "ON_ERROR_STOP=1", *(["-d", database] if database else [])],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=os.environ | {"PGCLIENTENCODING": "UTF8"})

    def ask(self, sql):
        mark = uuid4().hex
        answer = []
        try:
            self.psql.stdin.write(f"{sql}\n\\echo {mark}\n".encode())
            self.psql.stdin.flush()
        except OSError:
            raise Failed(self.PROBLEM) from None
        for line in self.psql.stdout:
            line = line.decode().rstrip("\r\n")
            if line == mark:
                return "\n".join(answer)
            answer.append(line)
        raise Failed(self.PROBLEM)

    def close(self):
        self.psql.stdin.close()
        self.psql.stdout.close()
        self.psql.wait()


@contextmanager
def session(database=None):
    opened = Session(database)
    try:
        yield opened
    finally:
        opened.close()


# ---- Taking a backup

def add_files(archive, root, done):
    """Files never change after they are written. One that is removed meanwhile no longer belongs to any row."""
    for path in sorted(root.rglob("*")):
        name = path.relative_to(root).as_posix()
        if name in done or path.is_symlink() or not path.is_file():
            continue
        try:
            with path.open("rb") as content:
                entry = tarfile.TarInfo("files/" + name)
                entry.size = os.fstat(content.fileno()).st_size
                archive.addfile(entry, content)
        except FileNotFoundError:
            continue
        done[name] = entry.size


def write_archive(archive, db, root, work):
    files = {}
    add_files(archive, root, files)
    db.ask(SETTINGS + " BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;")
    taken_at, snapshot = datetime.now(timezone.utc), db.ask("SELECT pg_export_snapshot();")
    dump = work / "db.dump"
    run("pg_dump", "-Fc", "--no-unlogged-table-data", "--snapshot", snapshot, "-f", str(dump),
        say="Veritabanı dökümü alınamadı.")
    manifest = {
        "taken_at": taken_at.isoformat(timespec="seconds"),
        "server": db.ask("SELECT system_identifier FROM pg_control_system();"),
        "revision": db.ask("SELECT version_num FROM public.alembic_version;"),
        "tables": json.loads(db.ask(SUMMARY)),
        "references": json.loads(db.ask(REFERENCES)),
    }
    db.ask("COMMIT;")
    run("pg_restore", "--list", str(dump), say="Alınan döküm okunamıyor.")
    archive.add(dump, "db.dump")
    dump.unlink()
    add_files(archive, root, files)  # Uploads that arrived while the database was being read.
    manifest["missing"] = sorted(manifest["references"].keys() - files.keys())
    data = json.dumps(manifest, ensure_ascii=False).encode()
    entry = tarfile.TarInfo("manifest.json")
    entry.size = len(data)
    archive.addfile(entry, BytesIO(data))
    return manifest


def digest_of(path):
    with path.open("rb") as content:
        return hashlib.file_digest(content, "sha256").hexdigest()


def finish(partial, final, digest):
    """Give the file its name only after the disk returned exactly what was written."""
    with partial.open("rb+") as written:
        os.fsync(written.fileno())
    if digest_of(partial) != digest:
        raise Failed("Yazılan yedek geri okunduğunda farklı çıktı. Diski denetleyin.")
    partial.replace(final)


def prune(folder, keep_days, now):
    """Old backups hold people who have been deleted since. The newest ones stay even if no backup worked for weeks."""
    found = sorted(folder.glob("[0-9]*-[0-9]*" + SUFFIX), reverse=True)
    limit = f"{now - timedelta(days=keep_days):%Y%m%d-%H%M%S}"
    old = [path for path in found[ALWAYS_KEPT:] if path.name < limit]
    for path in old:
        path.unlink()
    return len(old)


def report(folder, **values):
    """Read by the monitoring script. Holds times and numbers, never data."""
    path = folder / "status.json"
    try:
        known = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        known = {}
    partial = path.with_suffix(".partial")
    partial.write_text(json.dumps(known | values, ensure_ascii=False, indent=1), encoding="utf-8")
    partial.replace(path)


def clear(folders):
    """Remove unfinished work, also what a power cut left behind: the work folder can hold a plain dump.

    Only for the backup that holds the lock. Another one may be writing at this moment.
    """
    for folder in folders:
        for path in folder.glob(".work-*"):
            shutil.rmtree(path)
        for path in folder.glob(".*" + SUFFIX + ".partial"):
            path.unlink()


def remember_erasures(db, folders):
    """Only adds lines. A database that was restored a moment ago knows fewer erasures than the list does."""
    db.ask("SELECT pg_advisory_lock(hashtextextended('dershane erasures', 0));")
    try:
        if db.ask("SELECT to_regclass('public.security_events') IS NULL;") == "t":
            return  # An installation that has not been upgraded yet.
        erased = {json.loads(line)["id"]: line for line in db.ask(ERASED).splitlines()}
        for folder in folders:
            path = folder / ERASED_LIST
            lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
            known = {json.loads(line)["id"] for line in lines}
            if new := [line for key, line in erased.items() if key not in known]:
                partial = path.with_suffix(".partial")
                with partial.open("w", encoding="utf-8", newline="\n") as output:
                    output.write("\n".join([*lines, *new]) + "\n")
                    output.flush()
                    os.fsync(output.fileno())
                partial.replace(path)
    finally:
        db.ask("SELECT pg_advisory_unlock(hashtextextended('dershane erasures', 0));")


def need_whole_view(db):
    if db.ask("SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname=current_user;") != "t":
        raise Failed("Yedek rolü bütün kurumları göremiyor. Satır güvenliğini aşabilen yönetici rolü gerekir.")


def need_targets(folders):
    if not (folders[0] / TARGET).is_file():
        raise Failed(f"Yedek klasöründe {TARGET} dosyası yok. Disk bağlı değil veya klasör hazırlanmamış.")
    if not all((folder / TARGET).is_file() for folder in folders):
        raise Failed(f"İkinci konumda {TARGET} dosyası yok. Disk bağlı değil veya klasör hazırlanmamış.")


def erased(options):
    os.umask(0o077)
    need_targets(options.to)
    with session() as db:
        need_whole_view(db)
        remember_erasures(db, options.to)
    print("Silinenler listesi güncel.")


def write_backup(options, folders, name):
    first, receiver = folders[0], serialization.load_pem_public_key(options.public.read_bytes())
    with session() as db:
        need_whole_view(db)
        remember_erasures(db, folders)
        if db.ask("SELECT pg_try_advisory_lock(hashtextextended('dershane backup', 0));") != "t":
            raise Failed("Başka bir yedek şu anda sürüyor.")
        try:
            clear(folders)
            with tempfile.TemporaryDirectory(dir=first, prefix=".work-") as work, (first / f".{name}.partial").open("xb") as output:
                sealer = Sealer(output, receiver)
                with tarfile.open(mode="w|", fileobj=sealer, bufsize=CHUNK) as archive:
                    manifest = write_archive(archive, db, options.files, Path(work))
                sealer.close()
            digest = sealer.digest.hexdigest()
            finish(first / f".{name}.partial", first / name, digest)
            for folder in folders[1:]:
                try:
                    shutil.copyfile(first / name, folder / f".{name}.partial")
                    finish(folder / f".{name}.partial", folder / name, digest)
                except OSError:
                    raise Failed("Yedek alındı ama ikinci konuma kopyalanamadı.") from None
        finally:
            clear(folders)
    return manifest


def take(options):
    folders, started, now = options.to, time.monotonic(), datetime.now(timezone.utc)
    os.umask(0o077)
    attempt, name = now.isoformat(timespec="seconds"), f"{now:%Y%m%d-%H%M%S}{SUFFIX}"
    if not (folders[0] / TARGET).is_file():
        raise Failed(f"Yedek klasöründe {TARGET} dosyası yok. Disk bağlı değil veya klasör hazırlanmamış.")
    try:
        if not options.files.is_dir():
            raise Failed("Yükleme klasörü bulunamadı.")
        need_targets(folders)
        manifest = write_backup(options, folders, name)
        removed = sum(prune(folder, options.keep_days, now) for folder in folders)
    except Exception as exc:
        report(folders[0], last_attempt=attempt, error=str(exc) if isinstance(exc, Failed) else type(exc).__name__)
        raise
    size, seconds = (folders[0] / name).stat().st_size, round(time.monotonic() - started, 1)
    for folder in folders:
        report(folder, last_attempt=attempt, last_success=manifest["taken_at"], error=None, file=name, bytes=size, seconds=seconds,
               copies=len(folders), missing_files=len(manifest["missing"]))
    rows = sum(int(count) for count, _ in manifest["tables"].values())
    print(f"Yedek alındı: {name}, {size / CHUNK:.1f} MB, {rows} satır, {len(folders)} kopya, {seconds} sn. Silinen eski yedek: {removed}.")
    if manifest["missing"]:
        print(f"UYARI: Kaydı olan {len(manifest['missing'])} dosya yükleme klasöründe yok.")


# ---- Opening and proving a backup

def newest(source):
    if source.is_file():
        return source
    if found := sorted(source.glob("*" + SUFFIX)):
        return found[-1]
    raise Failed("Klasörde yedek yok.")


def unpack(backup, private, target, files=True):
    """Write the parts below `target` and return the manifest with the size of every file in the archive."""
    sizes, manifest = {}, None
    with backup.open("rb") as source:
        opener = Opener(source, serialization.load_pem_private_key(private.read_bytes(), None))
        with tarfile.open(mode="r|", fileobj=opener, bufsize=CHUNK) as archive:
            for entry in archive:
                if entry.name == "manifest.json":
                    manifest = json.load(archive.extractfile(entry))
                elif entry.name.startswith("files/"):
                    sizes[entry.name.removeprefix("files/")] = entry.size
                    if files:
                        archive.extract(entry, target, filter="data")
                else:
                    archive.extract(entry, target, filter="data")
        while opener.read(CHUNK):  # The end mark of the file itself, behind the end of the archive.
            pass
    if manifest is None:
        raise Failed("Yedeğin içeriği eksik.")
    return manifest, sizes


def open_backup(options):
    options.to.mkdir(mode=0o700, parents=True, exist_ok=True)
    if any(options.to.iterdir()):
        raise Failed("Hedef klasör boş değil.")
    manifest, sizes = unpack(newest(options.source), options.private, options.to)
    (options.to / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Yedek açıldı. Alındığı an: {manifest['taken_at']}, sürüm: {manifest['revision']}, {len(sizes)} dosya.")


def verify(options):
    started, backup = time.monotonic(), newest(options.source)
    database, created, roles = f"dershane_prova_{uuid4().hex[:12]}", False, []
    with tempfile.TemporaryDirectory(prefix="dershane-prova-") as work, session() as server:
        try:
            manifest, sizes = unpack(backup, options.private, Path(work), files=False)
            if server.ask("SELECT system_identifier FROM pg_control_system();") == manifest["server"]:
                raise Failed("Bu sunucu yedeğin alındığı sunucu. Provayı ayrı bir PostgreSQL'de yapın.")
            for role in ("dershane_app", "dershane_lookup"):
                if server.ask(f"SELECT count(*) FROM pg_roles WHERE rolname='{role}';") == "0":
                    server.ask(f"CREATE ROLE {role} NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION NOINHERIT;")
                    roles.append(role)
            server.ask(f"CREATE DATABASE {database} TEMPLATE template0 ENCODING 'UTF8';")
            created = True
            run("pg_restore", "--single-transaction", "-d", database, str(Path(work) / "db.dump"), say="Yedek geri yüklenemedi.")
            with session(database) as restored:
                restored.ask(SETTINGS)
                checks = {
                    "bütün satırlar aynı": json.loads(restored.ask(SUMMARY)) == manifest["tables"],
                    "sürüm aynı": restored.ask("SELECT version_num FROM public.alembic_version;") == manifest["revision"],
                    **json.loads(restored.ask(PROTECTION)),
                    "kurum seçilmeden kayıt görünmez": restored.ask(
                        "SET ROLE dershane_app; SELECT count(*) FROM public.users; RESET ROLE;") == "0",
                }
            checks["dosyalar tam"] = all(path in sizes and size in (None, sizes[path]) for path, size
                                         in manifest["references"].items() if path not in manifest["missing"])
        finally:
            if created:
                server.ask(f"DROP DATABASE {database} WITH (FORCE);")
            for role in roles:
                server.ask(f"DROP ROLE {role};")
    for name, passed in checks.items():
        print(("GEÇTİ   " if passed else "KALDI   ") + name)
    age = datetime.now(timezone.utc) - datetime.fromisoformat(manifest["taken_at"])
    rows = sum(int(count) for count, _ in manifest["tables"].values())
    print(f"{backup.name}: {rows} satır, {len(sizes)} dosya. Yedeğin yaşı {age.total_seconds() / 3600:.1f} saat, "
          f"geri yükleme ve denetim {time.monotonic() - started:.1f} sn.")
    if manifest["missing"]:
        print(f"UYARI: {len(manifest['missing'])} dosya yedek alınırken de yoktu.")
    if not all(checks.values()):
        raise Failed("Yedek provası başarısız.")


def keys(options):
    options.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    private = X25519PrivateKey.generate()
    for name, mode, data in (
        ("dershane-yedek.key", 0o600, private.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                            serialization.NoEncryption())),
        ("dershane-yedek.pub", 0o644, private.public_key().public_bytes(serialization.Encoding.PEM,
                                                                        serialization.PublicFormat.SubjectPublicKeyInfo))):
        with open(os.open(options.folder / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode), "wb") as output:
            output.write(data)
    print("Anahtarlar yazıldı. Sunucuya yalnız dershane-yedek.pub gider. dershane-yedek.key kaybolursa hiçbir yedek açılamaz:\n"
          "iki ayrı güvenli yerde saklayın, sunucuya kopyalamayın.")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(required=True)
    command = commands.add_parser("keys")
    command.add_argument("folder", type=Path)
    command.set_defaults(work=keys)
    command = commands.add_parser("take")
    command.add_argument("--files", type=Path, required=True)
    command.add_argument("--to", type=Path, required=True, action="append")
    command.add_argument("--public", type=Path, required=True)
    command.add_argument("--keep-days", type=int, default=35)
    command.set_defaults(work=take)
    command = commands.add_parser("erased")
    command.add_argument("--to", type=Path, required=True, action="append")
    command.set_defaults(work=erased)
    for name, work in (("verify", verify), ("open", open_backup)):
        command = commands.add_parser(name)
        command.add_argument("--from", dest="source", type=Path, required=True)
        command.add_argument("--private", type=Path, required=True)
        command.set_defaults(work=work)
    command.add_argument("--to", type=Path, required=True)
    options = parser.parse_args()
    try:
        options.work(options)
    except Failed as exc:
        sys.exit(f"HATA: {exc}")


if __name__ == "__main__":
    main()
