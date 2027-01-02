"""What personal data the application keeps, why, who reads it and where it goes.

The institution decides the legal basis and the retention period in its settings. Every table belongs to one entry here
or to NOT_PERSONAL, and test_privacy.py fails when a new table belongs to neither.
"""
OWN = "öğrencinin kendisi ve yetkili velisi"
STAFF = "Müdür ve öğrenciden sorumlu personel"

INVENTORY = {
    "identity": dict(
        title="Kimlik ve iletişim", people="Öğrenci, veli ve personel",
        data="Ad, soyad, e-posta, telefon, görev, sınıf veya branş, öğrenci numarası. T.C. kimlik numarası yalnız girildiyse tutulur ve şifrelidir.",
        purpose="Hesap açmak, kişiyi tanımak ve iletişim kurmak",
        readers=f"{STAFF}. Personelin bilgilerini yalnız müdür görür.",
        suggestion="contract", tables=("users", "student_profiles", "teacher_profiles")),
    "family": dict(
        title="Veli bağı ve acil durum kişisi", people="Veli, öğrencinin yakını",
        data="Yakınlık, yetkiler, kimlik kontrolünün tarihi, acil durumda aranacak kişinin adı ve şifreli telefonu",
        purpose="Bilgiyi doğru veliye açmak, acil durumda yakınını aramak",
        readers="Müdür ve öğrenciden sorumlu rehberlikçi",
        suggestion="contract", tables=("student_parents",)),
    "lessons": dict(
        title="Ders, etüt ve yoklama", people="Öğrenci ve öğretmen",
        data="Program, bulunduğu sınıflar, etüt ve görüşmeler, sırada beklediği dolu saatler, katılım durumu, yoklama notu, devamsızlık için yapılan veli aramaları ve sonuçları",
        purpose="Eğitimi planlamak, devamsızlığı izlemek ve veliye bildirmek",
        readers=f"{STAFF}, {OWN}",
        suggestion="contract", tables=("class_schedules", "study_sessions", "study_session_students", "study_waits", "lesson_marks", "attendance_corrections", "class_stays", "call_tasks", "call_notes")),
    "education": dict(
        title="Ödev, deneme, not ve başarı uyarısı", people="Öğrenci",
        data="Ödev ve teslim dosyaları, deneme sonuçları, eksik konular için onaylanan çalışmalar, öğretmen notları, başarı düşüşü uyarıları ve çözüm notları",
        purpose="Başarıyı izlemek ve desteklemek",
        readers=f"{STAFF}, {OWN}. Öğretmen notunu veli yalnız onaydan sonra görür. Uyarıları müdür, rehberlikçi ve koç görür.",
        suggestion="contract",
        tables=("homeworks", "homework_submissions", "practice_exams", "personal_exams", "study_plans", "student_risk_logs",
                "teacher_notes", "teacher_note_recipients")),
    "staff": dict(
        title="Personel çalışma kayıtları", people="Öğretmen, koç ve rehberlikçi",
        data="Uygun saatler, izin tarihleri ve gerekçesi, sorumlu olunan öğrenciler",
        purpose="Program yapmak ve erişimi görevle sınırlamak",
        readers="Müdür. Uygun saatleri öğrenci de görür.",
        suggestion="contract", tables=("teacher_availabilities", "teacher_leaves", "lesson_changes", "timetable_drafts", "staff_scopes")),
    "money": dict(
        title="Sözleşme ve taksitler", people="Öğrenci ve ödeme sorumlusu veli",
        data="Sözleşme tutarı, taksitler, ödeme tarihi ve yöntemi, belge numarası, geri alınan tahsilat ve nedeni, hatırlatmalar, kayıt ve ayrılma dosyasında "
             "yapılan işlemler. Kart bilgisi alınmaz.",
        purpose="Ücreti izlemek ve tahsil etmek",
        readers="Müdür, öğrencinin kendisi ve ödeme sorumlusu veli. Kayıt ve ayrılma dosyasını yalnız müdür görür.",
        suggestion="law", tables=("contracts", "installments", "payments", "installment_reminders", "enrolment_files")),
    "messages": dict(
        title="Bildirimler ve e-postalar", people="Bütün kullanıcılar",
        data="Bildirim başlığı ve metni, okunma durumu, bildirimi açan cihazın adresi, gönderilen iletinin başlığı ve sonucu",
        purpose="Devamsızlık, ödev, etüt ve taksit bilgisini iletmek",
        readers="Yalnız bildirimin alıcısı. Teslim edilemeyen iletinin başlığını ve nedenini müdür de görür.",
        suggestion="contract", tables=("notifications", "device_tokens", "deliveries")),
    "security": dict(
        title="Giriş ve işlem kayıtları", people="Bütün kullanıcılar",
        data="Açık oturumlar ve cihaz türü, iki adımlı doğrulama, kimin hangi işlemi yaptığı, reddedilen girişler, "
             "aydınlatma ve açık rıza kayıtları, kişisel veri başvuruları",
        purpose="Hesapları korumak, yapılan işlemi sonradan gösterebilmek",
        readers="Müdür. Herkes kendi açık oturumlarını görür.",
        suggestion="interest", tables=("account_grants", "second_factors", "audit_logs", "security_events", "data_requests")),
    "candidates": dict(
        title="Aday öğrenciler", people="Kayıt için başvuran öğrenci ve velisi",
        data="Ad, sınıf düzeyi, okul, velinin adı ve iletişim bilgileri, görüşmeler, verilen teklif, tanıtım iletişimi izni",
        purpose="Başvuruyu izlemek ve kayıt görüşmesi yapmak",
        readers="Müdür",
        suggestion="contract", tables=("candidates", "candidate_events")),
    "papers": dict(
        title="Öğrenci belgeleri", people="Öğrenci",
        data="Kurumun istediği belgelerden hangilerinin teslim alındığı ve yüklendiyse belgenin kendisi",
        purpose="Kayıt için gereken belgeleri tamamlamak",
        readers="Müdür. Açılan her belge güvenlik olaylarına yazılır.",
        suggestion="contract", tables=("student_papers",)),
}
NOT_PERSONAL = {
    "tenants": "Kurumun kendi bilgileri", "classrooms": "Derslikler", "exam_layouts": "Deneme listelerinin sütun düzenleri ve düzeni kaydeden personel",
    "exam_uploads": "Yüklenen deneme dosyalarının adı, yükleyen ve geri alan personel, geri alma nedeni", "tenant_holidays": "Tatil günleri",
    "cash_counts": "Gün sonu kasa sayımları. Yalnız günün toplamlarını ve sayan personeli tutar",
    "request_counters": "Kısa süreli istek sayacı. Adresin yalnız özetini tutar, süresi dolan satır silinir",
}
