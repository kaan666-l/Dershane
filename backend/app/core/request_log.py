"""Request ids, one structured access record per request and error bodies that never repeat what was sent."""
import json
import logging
import sys
from time import perf_counter
from uuid import uuid4

from fastapi import HTTPException, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException as FrameworkError

HEADER = "X-Request-ID"
VERSION = "/api/v1"
METHODS = {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"}

logger = logging.getLogger("dershane.access")
logger.setLevel(logging.INFO)
logger.propagate = False


def mask_websocket_address(record):
    """Uvicorn reports websocket attempts with the client address and the raw URL."""
    if '"WebSocket %s"' in str(record.msg):
        record.args = ("-", "-", *record.args[2:])
    return True


def start_access_log():
    """Replace uvicorn's access record, which holds the raw URL and the client address.

    Called on startup. Uvicorn has configured logging by then and has not accepted a connection yet.
    """
    if not logger.handlers:
        logger.addHandler(logging.StreamHandler(sys.stdout))
    raw = logging.getLogger("uvicorn.access")  # Same effect as uvicorn --no-access-log.
    raw.handlers.clear()
    raw.propagate = False
    logging.getLogger("uvicorn.error").addFilter(mask_websocket_address)


def route_address(scope):
    """The route template with the version the client asked for.

    A router that is included at the root and under /api/v1 has one route object, which holds the root path. Rate
    limits and the audit history rely on that. Here the two addresses must stay apart, see api_usage.py.
    """
    path = getattr(scope.get("route"), "path", None)
    if path and scope["path"].startswith(VERSION + "/") and not path.startswith(VERSION + "/"):
        return VERSION + path
    return path or "unmatched"


async def send_server_error(scope, receive, send):
    body = {"detail": "Beklenmeyen bir sorun oluştu. Lütfen daha sonra tekrar deneyin."}
    await JSONResponse(body, 500)(scope, receive, send)


class RequestLogMiddleware:
    """Outermost layer except for the security headers. Bodies pass through untouched."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request_id, started, status = uuid4().hex, perf_counter(), None
        state = scope.setdefault("state", {})
        state["request_id"] = request_id

        async def send_with_id(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                MutableHeaders(scope=message)[HEADER] = request_id
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        except Exception as exc:
            state["error_class"] = type(exc).__name__
            if status is None:
                await send_server_error(scope, receive, send_with_id)
        finally:
            error = state.get("error_class")
            entry = {
                "request_id": request_id,
                "method": scope["method"] if scope["method"] in METHODS else "OTHER",
                "route": route_address(scope),
                "status": status,
                "ms": round((perf_counter() - started) * 1000, 1),
            }
            if error:
                entry["error"] = error
            logger.log(logging.ERROR if error else logging.INFO, json.dumps(entry))


class SafeErrorMiddleware:
    """Answer unexpected errors inside the CORS layer.

    The exception is not raised again, because the server would print its text and stack trace.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = False

        async def track(message):
            nonlocal started
            started = started or message["type"] == "http.response.start"
            await send(message)

        try:
            await self.app(scope, receive, track)
        except Exception as exc:
            scope.setdefault("state", {})["error_class"] = type(exc).__name__
            if not started:
                await send_server_error(scope, receive, send)


# Texts produced by the framework itself. Everything else was written for the user and is kept.
FRAMEWORK_TEXTS = ("Not Found", "Method Not Allowed", "Not authenticated", "There was an error parsing the body")
STATUS_TEXTS = {
    400: "Gönderilen bilgiler okunamadı.",
    401: "Kimlik bilgileri doğrulanamadı.",
    404: "Aradığınız sayfa veya kayıt bulunamadı.",
    405: "Bu işlem burada kullanılamaz.",
}


async def http_error(request: Request, exc: FrameworkError):
    if not isinstance(exc, HTTPException) or exc.detail in FRAMEWORK_TEXTS:
        detail = STATUS_TEXTS.get(exc.status_code, "İşlem tamamlanamadı.")
        exc = FrameworkError(exc.status_code, detail, exc.headers)
    return await http_exception_handler(request, exc)


# Validator messages that may be shown. Any other text can contain the submitted value, for example the
# standard library's "Invalid isoformat string", so it is replaced. Add new validator messages here.
RULES = {text: text for text in (
    "Görüşmenin sonucunu yazın.",
    "Sınav tarihi gelecekte olamaz.",
    "Bir konu iki kez yazılamaz.",
    "Her konu en az bir soru içermeli.",
    "Yerel saati HH:MM olarak girin.",
    "Derse girecek öğretmeni veya yeni saati seçin.",
    "Ders bitişi başlangıçtan sonra olmalı.",
    "Dönem birbirini izleyen iki yıl olmalı.",
    "Destek sorumlusunun adını ve telefonunu birlikte yazın.",
    "Kritik oran yüksek uyarı oranından küçük olamaz.",
    "Telefon veya e-posta yazın.",
    "Velinin adını ve soyadını birlikte yazın.",
    "Sıradaki işin türünü ve zamanını birlikte seçin.",
    "Teklifin tutarını ve taksit sayısını yazın.",
    "Çalışma günlerini ve saatlerini kontrol edin.",
    "Geçerli bir saat girin.",
    "Bitiş zamanı, başlangıç zamanından sonra olmalıdır.",
    "Bir etüt seansı gece yarısını geçemez (başlangıç ve bitiş aynı takvim günü içinde olmalıdır).",
    "Bitiş başlangıçtan sonra olmalı.",
    "Tek bir öğrenci, grup veya sınıf seçin.",
    "Aynı öğrenci iki kez seçilemez.",
    "Bir etiket iki kez seçilemez.",
    "En az bir yetki seçin. Hiçbirini görmeyecekse bağı kaldırın.",
    "Acil durum kişisinin adını ve telefonunu birlikte yazın.",
    "Neyin düzeltilmesini veya neye itiraz edildiğini yazın.",
    "Başvurunun geldiği gün bugün veya son bir yıl içinde olmalı.",
    "Başvurunun neden kabul edilmediğini yazın.",
    "İnceleyen kişinin adını ve inceleme gününü birlikte yazın.",
    "İnceleme günü bugünden sonra olamaz.",
    "Kayıt veya ayrılma günü bugünden en çok bir yıl uzak olabilir.",
)} | {
    "Tarih/saat alanı timezone bilgisi içermelidir (ör. '2026-09-10T09:00:00+03:00').": "Tarih ve saati eksiksiz girin.",
    "Yoklama durumu sadece COMPLETED (Katıldı) veya ABSENT (Devamsız) olabilir.":
        "Yoklama durumu katıldı veya devamsız olmalı.",
}

LABELS = {
    "email": "E-posta", "smtp_from_email": "E-posta", "contact": "İletişim e-postası", "password": "Parola",
    "smtp_password": "Parola", "smtp_username": "Kullanıcı adı", "smtp_server": "Gönderim sunucusu",
    "smtp_port": "Bağlantı numarası", "sender": "Gönderen adı", "code": "Kod", "subdomain": "Kurum kodu",
    "tenant_name": "Kurum adı", "first_name": "Ad", "last_name": "Soyad", "name": "Ad", "phone": "Telefon",
    "tc_no": "T.C. kimlik numarası", "role": "Görev", "branch": "Branş", "grade_level": "Sınıf düzeyi",
    "class_branch": "Şube", "student_number": "Öğrenci numarası", "number": "Öğrenci numarası", "classroom_id": "Derslik", "target_classroom_id": "Sınıf", "capacity": "Kapasite",
    "student_id": "Öğrenci", "student_ids": "Öğrenciler", "parent_id": "Veli", "teacher_id": "Öğretmen",
    "subject": "Ders", "term": "Dönem", "title": "Başlık", "description": "Açıklama", "notes": "Not", "note": "Not", "body": "Not",
    "reason": "Gerekçe", "lesson_id": "Ders", "tags": "Etiketler", "status": "Durum", "day": "Gün", "days": "Günler", "day_of_week": "Gün",
    "start": "Başlangıç", "end": "Bitiş", "start_time": "Başlangıç saati", "end_time": "Bitiş saati",
    "start_datetime": "Başlangıç zamanı", "end_datetime": "Bitiş zamanı", "due_date": "Son tarih",
    "exam_date": "Sınav tarihi", "topics": "Konular", "topic": "Konu", "correct": "Doğru", "wrong": "Yanlış",
    "blank": "Boş", "file": "Dosya", "address": "Adres", "term": "Dönem", "total_amount": "Toplam tutar",
    "installment_count": "Taksit sayısı", "first_due_date": "İlk taksit tarihi", "payment_method": "Ödeme yöntemi",
    "provider_ref": "Belge numarası", "iban": "IBAN", "tax_number": "Vergi numarası",
    "level": "Sınıf düzeyi", "school": "Okul", "contact_first": "Velinin adı", "contact_last": "Velinin soyadı", "next_at": "Sıradaki işin zamanı",
    "amount": "Tutar", "count": "Taksit sayısı", "first_due_date": "İlk taksit günü",
    "support": "Destek sorumlusu", "support_phone": "Destek telefonu", "source": "Dayanak", "on_date": "Gün", "reviewed_by": "İnceleyen", "reviewed_on": "İnceleme günü",
    "billing_address": "Fatura adresi", "reminder_days": "Hatırlatma günü",
}

OUT_OF_RANGE = "izin verilen aralıkta değil"
NOT_AN_OPTION = "sunulan seçeneklerden biri değil"
REASONS = {
    "missing": "zorunlu", "string_too_short": "çok kısa", "string_too_long": "çok uzun",
    "too_short": "için seçim eksik", "too_long": "için çok fazla seçim yapıldı",
    "greater_than": OUT_OF_RANGE, "greater_than_equal": OUT_OF_RANGE,
    "less_than": OUT_OF_RANGE, "less_than_equal": OUT_OF_RANGE,
    "enum": NOT_AN_OPTION, "literal_error": NOT_AN_OPTION,
}


def safe_message(kind, loc, original):
    if kind == "json_invalid":
        return STATUS_TEXTS[400]
    if kind == "extra_forbidden":
        return "Beklenmeyen bir bilgi gönderildi."
    if kind == "value_error" and (rule := RULES.get(original.removeprefix("Value error, "))):
        return rule
    reason = REASONS.get(kind, "geçersiz")
    if kind.startswith(("int", "float", "decimal")):
        reason = "geçerli bir sayı değil"
    elif kind.startswith(("date", "time")):
        reason = "geçerli bir tarih veya saat değil"
    # The first part of loc is the source (body, query, path). Numbers are list positions.
    names = [part for part in loc[1:] if isinstance(part, str)]
    label = LABELS.get(names[-1]) if names else None
    return f"{label} alanı {reason}." if label else f"Bu alan {reason}."


async def validation_error(_: Request, exc: RequestValidationError):
    """Keep type and loc for the web client. The input, its context and unknown field names are left out."""
    detail = []
    for error in exc.errors():
        kind, loc = error["type"], tuple(error["loc"])
        if kind == "extra_forbidden":
            loc = loc[:-1]  # The last part is a name chosen by the sender.
        detail.append({"type": kind, "loc": loc, "msg": safe_message(kind, loc, error["msg"])})
    return JSONResponse({"detail": detail}, 422)
