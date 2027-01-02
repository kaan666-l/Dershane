"""Watches the site from outside the application and tells the responsible person. See deploy/monitoring.md.

    python monitor.py CONFIG.json           one round, started every minute by a timer
    python monitor.py CONFIG.json --test    sends a trial message through every channel

It needs nothing but Python 3.12 or newer, so it still works when the application does not. A problem is told when it is
confirmed, again every four hours while it lasts, and once more when it is over. A message that no channel accepted is
tried again in the next round. Messages and output hold no personal data, no passwords and no channel address.
"""
import argparse
import json
import os
import shutil
import smtplib
import socket
import ssl
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

TIMEOUT = 10
REPEAT = timedelta(hours=4)
CERTIFICATE_DAYS = 14
DISK_PERCENT = 10
# Both must be reached within the period that log_command covers, so one failed request at night wakes nobody.
ERROR_COUNT, ERROR_PERCENT = 5, 5
# A single lost connection is not an outage. The other checks do not change from one minute to the next.
CONFIRM = {"site": 2, "database": 2, "errors": 2}
KEYS = {"name", "state", "site", "disks", "backup", "backup_hours", "log_command", "webhook", "mail", "heartbeat"}
MAIL_KEYS = {"server", "port", "username", "password", "from", "to"}


class Failed(Exception):
    """A sentence for the person who set up the monitoring. It never holds a password or a channel address."""


class NoRedirect(HTTPRedirectHandler):
    """A redirected message would arrive nowhere and still look delivered."""

    def redirect_request(self, *_):
        return None


def request(url, body=None):
    headers = {"Content-Type": "application/json", "User-Agent": "dershane-monitor"}
    try:
        with build_opener(NoRedirect).open(Request(url, body, headers), timeout=TIMEOUT) as answer:
            return answer.read(10_000)
    except HTTPError as exc:
        exc.close()
        raise


# ---- Checks. Each returns {name: problem or None}. A name that is left out keeps its earlier state.

def check_site(base):
    try:
        if json.loads(request(base + "/health"))["status"] != "ok":
            raise ValueError
    except HTTPError as exc:
        return {"site": f"Sunucu yanıt veriyor ama uygulama çalışmıyor (kod {exc.code})."}
    except (OSError, HTTPException):
        return {"site": "Siteye ulaşılamıyor."}
    except (ValueError, KeyError, TypeError):
        return {"site": "Site beklenen yanıtı vermiyor."}
    try:
        request(base + "/ready")
    except HTTPError as exc:
        return {"site": None, "database": f"Uygulama çalışıyor ama veritabanına ulaşamıyor (kod {exc.code})."}
    except (OSError, HTTPException):
        return {"site": None, "database": "Veritabanı denetimi yanıt vermiyor."}
    return {"site": None, "database": None}


def check_certificate(base, now):
    address = urlsplit(base)
    try:
        with (socket.create_connection((address.hostname, address.port or 443), TIMEOUT) as plain,
              ssl.create_default_context(ssl.Purpose.SERVER_AUTH).wrap_socket(plain, server_hostname=address.hostname) as tls):
            end = ssl.cert_time_to_seconds(tls.getpeercert()["notAfter"])
    except ssl.SSLCertVerificationError:
        return {"certificate": "Sitenin güvenlik sertifikası geçersiz veya süresi dolmuş."}
    except OSError:
        return {}  # check_site reports a site that cannot be reached.
    days = int((end - now.timestamp()) // 86400)
    return {"certificate": f"Sitenin güvenlik sertifikası {days} gün sonra doluyor ve yenilenmemiş." if days < CERTIFICATE_DAYS else None}


def check_disk(path):
    try:
        usage = shutil.disk_usage(path)
    except OSError:
        return {f"disk {path}": f"{path} okunamıyor. Disk bağlı olmayabilir."}
    free = usage.free * 100 / usage.total
    return {f"disk {path}": f"{path} diskinde %{free:.0f} boş yer kaldı." if free < DISK_PERCENT else None}


def check_backup(path, hours, now):
    """Reads the status.json that backup.py writes. Old is a problem too: a backup that never starts reports nothing."""
    try:
        status = json.loads(Path(path).read_text(encoding="utf-8"))
        last = status.get("last_success")
        age = (now - datetime.fromisoformat(last)).total_seconds() / 3600 if last else None
        error, missing = status.get("error"), status.get("missing_files", 0)
    except (OSError, ValueError, TypeError, AttributeError):
        return {"backup": "Yedek kaydı okunamıyor. Yedek diski bağlı olmayabilir."}
    since = f"Son başarılı yedek {age:.0f} saat önce." if last else "Hiç başarılı yedek yok."
    if error:
        problem = f"Yedek alınamadı: {error} {since}"
    else:
        problem = since if age is None or age > hours else None
    return {"backup": problem,
            "backup files": f"Kaydı olan {missing} dosya yükleme klasöründe yok." if missing else None}


def check_errors(command):
    """Counts failed answers in the request log of the application. The two health addresses have their own checks."""
    try:
        done = subprocess.run(command, capture_output=True, timeout=30, check=True)
    except (OSError, subprocess.SubprocessError):
        return {"errors": "Uygulamanın istek kaydı okunamıyor."}
    total = failed = 0
    for line in done.stdout.splitlines():
        try:
            entry = json.loads(line)
            status, route = entry["status"], entry["route"]
        except (ValueError, KeyError, TypeError):
            continue
        if route not in ("/health", "/ready"):
            total += 1
            failed += status is None or status >= 500
    many = failed >= ERROR_COUNT and failed * 100 >= total * ERROR_PERCENT
    return {"errors": f"Son {total} istekten {failed} tanesi hata verdi." if many else None}


def check_all(config, now):
    results = {}
    if site := config.get("site"):
        results |= check_site(site) | check_certificate(site, now)
    for path in config.get("disks", []):
        results |= check_disk(path)
    if path := config.get("backup"):
        results |= check_backup(path, config.get("backup_hours", 12), now)
    if command := config.get("log_command"):
        results |= check_errors(command)
    return results


# ---- Telling

def send_mail(mail, text):
    message = EmailMessage()
    message["From"], message["To"], message["Subject"] = mail["from"], mail["to"], text.splitlines()[0]
    message.set_content(text)
    context, direct = ssl.create_default_context(ssl.Purpose.SERVER_AUTH), mail["port"] == 465
    with (smtplib.SMTP_SSL(mail["server"], 465, timeout=TIMEOUT, context=context) if direct
          else smtplib.SMTP(mail["server"], mail["port"], timeout=TIMEOUT)) as server:
        if not direct:
            server.starttls(context=context)
        server.login(mail["username"], mail["password"])
        server.send_message(message)


def tell(config, check, state, text):
    """Return the names of the channels that accepted the message and of those that did not."""
    accepted, refused = [], []
    body = json.dumps({"text": text, "check": check, "state": state}, ensure_ascii=False).encode()
    channels = {"webhook": lambda: request(config["webhook"], body), "mail": lambda: send_mail(config["mail"], text)}
    for name, send in channels.items():
        if name in config:
            try:
                send()
                accepted.append(name)
            except (OSError, HTTPException, smtplib.SMTPException) as exc:
                refused.append(f"{name} ({type(exc).__name__})")  # The text of the error can hold the address.
    return accepted, refused


def local(moment):
    return f"{moment.astimezone():%d.%m.%Y %H:%M}"


def watch(config, results, state, now):
    """Update the state in place, tell what changed and return the channels that failed."""
    failures = []
    for check, problem in results.items():
        entry = state.get(check)
        if problem:
            entry = state.setdefault(check, {"since": now.isoformat(), "count": 0, "told": None})
            entry["count"] += 1
            told = entry["told"] and datetime.fromisoformat(entry["told"])
            if entry["count"] < CONFIRM.get(check, 1) or told and now - told < REPEAT:
                continue
            kind, head, tail = "problem", "SÜRÜYOR" if told else "SORUN", f"Başlangıç: {local(datetime.fromisoformat(entry['since']))}"
            entry["problem"] = problem
        elif entry and entry["told"]:
            minutes = (now - datetime.fromisoformat(entry["since"])).total_seconds() / 60
            kind, head, problem, tail = "resolved", "DÜZELDİ", entry["problem"], f"Sorun {minutes:.0f} dakika sürdü."
        else:
            state.pop(check, None)
            continue
        accepted, refused = tell(config, check, kind, f"{head} · {config['name']}: {problem}\n{tail}")
        failures += refused
        if accepted and kind == "problem":
            entry["told"] = now.isoformat()
        elif accepted:
            del state[check]
    return failures


def load(path):
    try:
        if os.name == "posix" and path.stat().st_mode & 0o077:
            raise Failed("Ayar dosyasını başkaları okuyabiliyor. İzinlerini 0600 yapın.")
        config = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise Failed("Ayar dosyası okunamıyor.") from None
    if unknown := config.keys() - KEYS:
        raise Failed(f"Bilinmeyen ayar: {', '.join(sorted(unknown))}.")
    if missing := [key for key in ("name", "state") if not config.get(key)]:
        raise Failed(f"Eksik ayar: {', '.join(missing)}.")
    if not ("webhook" in config or "mail" in config):
        raise Failed("En az bir uyarı kanalı gerekli: webhook veya mail.")
    if "mail" in config and config["mail"].keys() != MAIL_KEYS:
        raise Failed(f"mail ayarında tam olarak şunlar olmalı: {', '.join(sorted(MAIL_KEYS))}.")
    if any(not config.get(key, "https://").startswith("https://") for key in ("site", "webhook", "heartbeat")):
        raise Failed("site, webhook ve heartbeat adresleri https:// ile başlamalı.")
    config["site"] = config.get("site", "").rstrip("/")
    return config


def run(config, now):
    path = Path(config["state"])
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {}  # First round. A lost state can only repeat a message, never hide one.
    results = check_all(config, now)
    failures = watch(config, results, state, now)
    partial = path.with_name(path.name + ".partial")
    partial.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    partial.replace(path)
    for check, problem in results.items():
        print(f"{check}: {problem or 'tamam'}")
    if "heartbeat" in config and not failures:
        try:
            request(config["heartbeat"])
        except (OSError, HTTPException) as exc:
            failures.append(f"heartbeat ({type(exc).__name__})")
    return failures


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("config", type=Path)
    parser.add_argument("--test", action="store_true")
    options = parser.parse_args()
    try:
        config = load(options.config)
        if options.test:
            accepted, failures = tell(config, "test", "test", f"DENEME · {config['name']}: Uyarı kanalı çalışıyor.")
            print(f"Kabul eden kanal: {', '.join(accepted) or 'yok'}. Alıcının iletiyi gördüğünü ayrıca doğrulayın.")
        else:
            failures = run(config, datetime.now(timezone.utc))
        if failures:
            raise Failed(f"Teslim edilemedi: {', '.join(failures)}.")
    except Failed as exc:
        sys.exit(f"HATA: {exc}")


if __name__ == "__main__":
    main()
