-- =====================================================================
-- Tenant İzolasyonu için PostgreSQL Row-Level Security (RLS) Politikaları
-- =====================================================================
-- Bu dosya bir Alembic migration'ı içinde `op.execute(...)` ile veya
-- doğrudan psql ile çalıştırılmalıdır. SQLAlchemy ORM modelleri RLS
-- politikalarını kendi başına oluşturamaz; bu tamamen PostgreSQL'e özgü,
-- ORM'den bağımsız bir güvenlik katmanıdır.
--
-- NASIL ÇALIŞIR: Uygulama her transaction başında
--     SET LOCAL app.current_tenant_id = '<uuid>';
-- komutunu çalıştırır (bkz. app/database.py -> get_db_session). Aşağıdaki
-- politikalar bu oturum değişkenini kullanarak satırları filtreler.
-- `current_setting(..., true)` -> ikinci parametre 'missing_ok'; değişken
-- set edilmemişse hata fırlatmak yerine NULL döner (ör. seed script'leri
-- veya süper-admin bağlamı gibi tenant context'i olmayan durumlar için —
-- bu durumda RLS hiçbir satırı döndürmez, ki bu "fail closed" davranışı
-- güvenlik açısından doğrudur).

ALTER TABLE users ENABLE ROW LEVEL SECURITY;
-- FORCE: tablo sahibi (owner) bağlantıları için bile politikayı zorunlu
-- kılar (varsayılan olarak RLS, tablo sahibini bypass eder).
ALTER TABLE users FORCE ROW LEVEL SECURITY;

CREATE POLICY tenant_isolation_users ON users
    USING (tenant_id = current_setting('app.current_tenant_id', true)::uuid);

ALTER TABLE student_profiles ENABLE ROW LEVEL SECURITY;
ALTER TABLE student_profiles FORCE ROW LEVEL SECURITY;

CREATE POLICY tenant_isolation_student_profiles ON student_profiles
    USING (tenant_id = current_setting('app.current_tenant_id', true)::uuid);

-- `tenants` tablosu genellikle sadece süper-admin panelinden yönetilir bu
-- yüzden RLS'e tabi tutulmadı; gerekirse benzer bir politika eklenebilir
-- (ör. her tenant sadece kendi satırını görebilsin diye `id = current_setting(...)`).
