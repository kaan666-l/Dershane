"""Everything the institution keeps about one person, as a workbook the person can read."""
from datetime import datetime
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font
from sqlalchemy import select, text

from ..core.config import APP_TZ
from ..core.data_inventory import INVENTORY
from ..models import StudentProfile
from .erasure import rules_of
from .planning import full_name
from .security_events import TITLES
from .student_files import safe

ROLES = {"MUDUR": "Müdür", "OGRETMEN": "Öğretmen", "REHBERLIKCI": "Rehberlikçi", "OGRENCI_KOCU": "Öğrenci koçu", "OGRENCI": "Öğrenci", "VELI": "Veli"}
BASES = {"contract": "Sözleşme", "law": "Kanun gereği", "interest": "Meşru menfaat", "claim": "Hakkın korunması", "consent": "Açık rıza"}
WORDS = {
    "PENDING": "Bekliyor", "CONFIRMED": "Onaylandı", "COMPLETED": "Tamamlandı", "MISSING": "Eksik", "ABSENT": "Gelmedi", "CANCELLED": "İptal edildi",
    "present": "Geldi", "late": "Geç geldi", "absent": "Yok", "excused": "İzinli", "pending": "Onay bekliyor", "approved": "Onaylandı",
    "revision": "Düzeltme istendi", "UNPAID": "Ödenmedi", "PAID": "Ödendi", "OVERDUE": "Gecikti", "CASH": "Nakit", "CREDIT_CARD": "Kredi kartı",
    "BANK_TRANSFER": "Havale veya EFT", "PROMISSORY_NOTE": "Senet", "LOW": "Düşük", "MEDIUM": "Orta", "HIGH": "Yüksek", "CRITICAL": "Kritik",
    "access": "Bilgi ve veri kopyası", "correct": "Düzeltme", "erase": "Silme", "object": "İtiraz", "open": "Yanıt bekliyor",
    "answered": "Yanıtlandı", "refused": "Reddedildi", "anne": "Anne", "baba": "Baba", "vasi": "Vasi", "diger": "Diğer", **TITLES,
}
CODED = {"Durum", "Önceki durum", "Yeni durum", "Yoklama", "Düzey", "Yöntem", "Talep", "Sonuç", "Yakınlık", "Olay"}  # These columns hold a code, never typed text.
DAYS = "(ARRAY['Pazartesi','Salı','Çarşamba','Perşembe','Cuma','Cumartesi','Pazar'])[day_of_week + 1]"
SHEETS = {
    "Veli bağları": """SELECT o.first_name || ' ' || o.last_name AS "Kişi", l.relation AS "Yakınlık", l.guardian AS "Ders bilgilerini görür",
        l.payer AS "Taksitleri görür", l.verified_at AS "Kontrol edildiği tarih", l.is_deleted AS "Bağ kaldırıldı"
        FROM student_parents l JOIN users o ON o.tenant_id = l.tenant_id AND o.id = CASE WHEN l.student_id = :p THEN l.parent_id ELSE l.student_id END
        WHERE l.tenant_id = :t AND (l.student_id = :p OR l.parent_id = :p) ORDER BY 1""",
    "Etüt ve yoklama": """SELECT s.start_datetime AS "Başlangıç", s.end_datetime AS "Bitiş", s.subject AS "Konu", s.status::text AS "Durum",
        coalesce(m.attendance_status, s.attendance_status) AS "Yoklama", coalesce(m.attendance_note, s.attendance_note) AS "Yoklama notu", s.notes AS "Not"
        FROM study_sessions s LEFT JOIN study_session_students m ON m.tenant_id = s.tenant_id AND m.session_id = s.id AND m.student_id = :p
        WHERE s.tenant_id = :t AND (s.student_id = :p OR m.student_id = :p) ORDER BY 1""",
    "Beklediği saatler": """SELECT created_at AS "Sıraya girdiği tarih", start_datetime AS "Başlangıç", end_datetime AS "Bitiş", subject AS "Konu",
        CASE outcome WHEN 'taken' THEN 'Saati aldı' WHEN 'left' THEN 'Sıradan çıktı' WHEN 'missed' THEN 'Ayrılan süre doldu' WHEN 'passed' THEN 'Saat geçti'
        ELSE 'Sırada' END AS "Son durum" FROM study_waits WHERE tenant_id = :t AND student_id = :p ORDER BY 1""",
    "Veli aramaları": """SELECT note.created_at AS "Tarih", CASE note.result WHEN 'reached' THEN 'Görüşüldü' ELSE 'Ulaşılamadı' END AS "Sonuç",
        note.text AS "Konuşulan", note.next_on AS "Sıradaki arama", jsonb_array_length(task.events) AS "Yok kaydı"
        FROM call_notes note JOIN call_tasks task ON task.tenant_id = note.tenant_id AND task.id = note.task_id
        WHERE note.tenant_id = :t AND task.student_id = :p ORDER BY 1""",
    "Önceki sınıflar": """SELECT class_name AS "Sınıf", started_at AS "Başlangıç", ended_at AS "Bitiş", CASE outcome WHEN 'moved' THEN 'Sınıf değiştirdi'
        WHEN 'graduated' THEN 'Mezun oldu' WHEN 'paused' THEN 'Kaydını dondurdu' ELSE 'Ayrıldı' END AS "Sonuç"
        FROM class_stays WHERE tenant_id = :t AND student_id = :p ORDER BY ended_at""",
    "Ders yoklaması": """SELECT start_datetime AS "Başlangıç", end_datetime AS "Bitiş", subject AS "Ders", status AS "Yoklama", note AS "Yoklama notu"
        FROM lesson_marks WHERE tenant_id = :t AND student_id = :p ORDER BY 1""",
    "Yoklama düzeltmeleri": """SELECT created_at AS "Düzeltildiği tarih", start_datetime AS "Başlangıç", subject AS "Ders", old_status AS "Önceki durum",
        new_status AS "Yeni durum", reason AS "Neden" FROM attendance_corrections WHERE tenant_id = :t AND student_id = :p ORDER BY 1""",
    "Verdiği ders ve etütler": """SELECT 'Haftalık ders' AS "Tür", subject AS "Konu", """ + DAYS + """ || ' ' || to_char(start_time, 'HH24:MI') AS "Zaman"
        FROM class_schedules WHERE tenant_id = :t AND teacher_id = :p
        UNION ALL SELECT 'Etüt', subject, to_char(start_datetime AT TIME ZONE 'Europe/Istanbul', 'DD.MM.YYYY HH24:MI')
        FROM study_sessions WHERE tenant_id = :t AND teacher_id = :p""",
    "Ödevler": """SELECT h.title AS "Ödev", h.due_date AS "Son gün", d.status::text AS "Durum", d.file_name AS "Yüklenen dosya"
        FROM homework_submissions d JOIN homeworks h ON h.tenant_id = d.tenant_id AND h.id = d.homework_id
        WHERE d.tenant_id = :t AND d.student_id = :p ORDER BY 2""",
    "Denemeler": """SELECT e.exam_date AS "Tarih", e.title AS "Deneme", e.source AS "Kaynak", r->>'topic' AS "Konu",
        (r->>'correct')::numeric AS "Doğru", (r->>'wrong')::numeric AS "Yanlış", (r->>'blank')::numeric AS "Boş"
        FROM (SELECT tenant_id, student_id, exam_date, title, topics, 'Kurum' AS source FROM practice_exams
              UNION ALL SELECT tenant_id, student_id, exam_date, title, topics, 'Kişisel' FROM personal_exams) e
        CROSS JOIN LATERAL jsonb_array_elements(e.topics) r WHERE e.tenant_id = :t AND e.student_id = :p ORDER BY 1, 2""",
    "Çalışma planı": """SELECT created_at AS "Onaylandığı tarih", topic AS "Konu", CASE kind WHEN 'study' THEN 'Etüt' ELSE 'Ödev' END AS "Çalışma",
        nullif(note, '') AS "Not", CASE outcome WHEN 'done' THEN 'Tamamlandı' WHEN 'dropped' THEN 'Vazgeçildi' ELSE 'Sürüyor' END AS "Son durum",
        closed_at AS "Kapatıldığı tarih" FROM study_plans WHERE tenant_id = :t AND student_id = :p ORDER BY 1""",
    "Öğretmen notları": """SELECT submitted_at AS "Tarih", body AS "Not", status AS "Durum" FROM teacher_notes
        WHERE tenant_id = :t AND student_id = :p ORDER BY 1""",
    "Başarı uyarıları": """SELECT created_at AS "Tarih", risk_level::text AS "Düzey", reason AS "Neden", resolved_at AS "Çözüldüğü tarih", resolution AS "Çözüm notu"
        FROM student_risk_logs WHERE tenant_id = :t AND student_id = :p ORDER BY 1""",
    "Çalışma kayıtları": """SELECT 'Uygun saat' AS "Tür", """ + DAYS + """ || ' ' || to_char(start_time, 'HH24:MI') || '-' || to_char(end_time, 'HH24:MI') AS "Zaman", NULL AS "Açıklama"
        FROM teacher_availabilities WHERE tenant_id = :t AND teacher_id = :p
        UNION ALL SELECT 'İzin', to_char(start_datetime AT TIME ZONE 'Europe/Istanbul', 'DD.MM.YYYY HH24:MI') || ' - '
            || to_char(end_datetime AT TIME ZONE 'Europe/Istanbul', 'DD.MM.YYYY HH24:MI'), reason
        FROM teacher_leaves WHERE tenant_id = :t AND teacher_id = :p""",
    "Taksitler": """SELECT c.total_amount AS "Sözleşme tutarı", i.installment_number AS "Taksit", i.amount AS "Tutar", i.due_date AS "Son ödeme",
        i.status::text AS "Durum", i.paid_at AS "Ödendiği gün", i.payment_method::text AS "Yöntem", i.payment_provider_ref AS "Belge no"
        FROM contracts c JOIN installments i ON i.tenant_id = c.tenant_id AND i.contract_id = c.id
        WHERE c.tenant_id = :t AND c.student_id = :p ORDER BY c.created_at, 2""",
    "Tahsilatlar": """SELECT p.paid_on AS "Gün", i.installment_number AS "Taksit", p.amount AS "Tutar", p.method AS "Yöntem", p.reference AS "Belge no",
        p.reason AS "Geri alınma nedeni" FROM payments p JOIN installments i ON i.tenant_id = p.tenant_id AND i.id = p.installment_id
        JOIN contracts c ON c.tenant_id = i.tenant_id AND c.id = i.contract_id
        WHERE p.tenant_id = :t AND c.student_id = :p ORDER BY p.position""",
    "Aday görüşmeleri": """SELECT e.created_at AS "Tarih", e.text AS "Not" FROM candidate_events e
        JOIN candidates c ON c.tenant_id = e.tenant_id AND c.id = e.candidate_id WHERE c.tenant_id = :t AND c.student_id = :p ORDER BY e.created_at, e.id""",
    "Belgeler": """SELECT title AS "Belge", nullif(term, '') AS "Dönem", CASE state WHEN 'received' THEN 'Teslim alındı' ELSE 'Gerekmiyor' END AS "Durumu",
        decided_at AS "İşlendiği tarih", file_name AS "Yüklenen dosya" FROM student_papers WHERE tenant_id = :t AND student_id = :p ORDER BY 4""",
    "Kayıt ve ayrılma dosyası": """SELECT CASE f.kind WHEN 'join' THEN 'Kayıt' ELSE 'Ayrılma' END AS "Dosya", f.on_date AS "Tarih",
        s->>'title' AS "İşlem", CASE s->>'state' WHEN 'done' THEN 'Yapıldı' WHEN 'skipped' THEN 'Gerekmiyor' ELSE 'Bekliyor' END AS "Durumu",
        (s->>'at')::timestamptz AS "İşaretlendiği tarih"
        FROM enrolment_files f CROSS JOIN LATERAL jsonb_array_elements(f.steps) WITH ORDINALITY list(s, line)
        WHERE f.tenant_id = :t AND f.student_id = :p ORDER BY f.created_at, line""",
    "Bildirimler": """SELECT created_at AS "Tarih", title AS "Başlık", message AS "Metin", is_read AS "Okundu" FROM notifications
        WHERE tenant_id = :t AND user_id = :p ORDER BY 1""",
    "Başvurular": """SELECT received_on AS "Geldiği gün", kind AS "Talep", detail AS "Açıklama", state AS "Sonuç", answer AS "Yanıt", closed_at AS "Yanıt tarihi"
        FROM data_requests WHERE tenant_id = :t AND person_id = :p ORDER BY 1""",
    "İşlemler": """SELECT created_at AS "Tarih", CASE action WHEN 'POST' THEN 'Kayıt' WHEN 'PUT' THEN 'Değişiklik' WHEN 'PATCH' THEN 'Değişiklik'
        WHEN 'DELETE' THEN 'Silme' WHEN 'GET' THEN 'Dosya indirme' WHEN 'ACCEPT' THEN 'Aydınlatma metnini okuma'
        WHEN 'CONSENT' THEN 'Açık rıza verme' WHEN 'REFUSE' THEN 'Açık rıza vermeme' ELSE 'Diğer' END AS "Yaptığı işlem"
        FROM audit_logs WHERE tenant_id = :t AND user_id = :p ORDER BY 1""",
    "Hesap olayları": """SELECT created_at AS "Tarih", kind AS "Olay" FROM security_events
        WHERE tenant_id = :t AND (subject_id = :p OR related_id = :p) ORDER BY 1""",
}


def shown(value, coded=False):
    if isinstance(value, bool):
        return "Evet" if value else "Hayır"
    if isinstance(value, datetime):
        return value.astimezone(APP_TZ).replace(tzinfo=None)
    if isinstance(value, str):
        return WORDS.get(value, value) if coded else safe(value)
    return value


def add_sheet(book, title, header, rows):
    sheet = book.create_sheet(title)
    sheet.append(header)
    for row in rows:
        sheet.append([shown(value, name in CODED) for name, value in zip(header, row, strict=True)])
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    for column in sheet.columns:
        width = max(len(str(cell.value or "")) for cell in column)
        sheet.column_dimensions[column[0].column_letter].width = min(width + 2, 60)
        for cell in column:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
            if isinstance(cell.value, datetime):
                cell.number_format = "dd.mm.yyyy hh:mm"
            elif cell.is_date:
                cell.number_format = "dd.mm.yyyy"


async def workbook(db, person):
    rules, profile = await rules_of(db, person.tenant_id), await db.scalar(select(StudentProfile).where(
        StudentProfile.tenant_id == person.tenant_id, StudentProfile.user_id == person.id, StudentProfile.is_deleted.is_(False)))
    book = Workbook()
    book.remove(book.active)
    known = [("Ad soyad", full_name(person.first_name, person.last_name)), ("Görev", ROLES[person.role.value]), ("E-posta", person.email),
             ("Telefon", person.phone), ("T.C. kimlik no", person.tc_no), ("Hesabın açıldığı tarih", person.created_at),
             ("Ayrıldığı tarih", person.left_at)]
    if profile:
        known += [("Sınıf", profile.class_branch), ("Öğrenci numarası", profile.student_number), ("Acil durum kişisi", profile.emergency_name), ("Acil durum telefonu", profile.emergency_phone)]
    add_sheet(book, "Kimlik", ("Bilgi", "Değer"), [row for row in known if row[1]])
    add_sheet(book, "Neden tutuluyor", ("Veri türü", "Tutulan bilgi", "Amaç", "Kim görür", "Hukuki dayanak", "Saklama süresi"), [
        (entry["title"], entry["data"], entry["purpose"], entry["readers"], BASES.get(rule.basis, "Kurum henüz belirlemedi"),
         "Kurum henüz belirlemedi" if rule.years is None else f"Ayrıldıktan sonra {rule.years} yıl")
        for part, entry in INVENTORY.items() for rule in (getattr(rules, part),)])
    for title, sql in SHEETS.items():
        result = await db.execute(text(sql), dict(t=person.tenant_id, p=person.id))
        if rows := result.all():
            add_sheet(book, title, list(result.keys()), rows)
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()
