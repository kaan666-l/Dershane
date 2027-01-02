# Yedekten kurtarma tatbikatı

Yedeği yalnız **taze ve yalıtılmış** bir ortama geri yükler. Çalışan veritabanının veya yükleme biriminin üzerine yazmaz. Komutlar [README.md](README.md) içindeki kabuk hazırlığını kullanır.

Kurtarma akışı 30.12.2026'da Windows'ta, Docker olmadan, iki taze yerel PostgreSQL 17 kümesi ve sentetik veriyle denendi. Yedek ve geri yükleme ayrıca geçici bir Linux sanal makinesinde Docker ile denendi. Bloklar birebir çalıştırılmadı. Kapsam README'deki "Doğrulanmayanlar" bölümünde yazar.

## 1. Yedek (canlı sunucu)

Veritabanı ve dosyalar aynı ana ait olsun diye `api` yedek süresince durur. `YONETICI` satır güvenliğini aşabilen rol olmalı.

```powershell
& {
    $ErrorActionPreference = 'Stop'; $PSNativeCommandUseErrorActionPreference = $true
    if (-not $run) { throw 'Önce kabuk hazırlığını çalıştırın.' }
    $env:RELEASE = 'CALISAN_SURUM'
    docker volume inspect dershane_private_uploads | Out-Null
    $backup = Join-Path $HOME "dershane-backup/$(Get-Date -Format 'yyyyMMdd-HHmmss')-$([guid]::NewGuid().ToString('N'))"
    New-PrivateDir $backup
    Set-Content "$backup/counts.sql" @'
SELECT tablename, (xpath('/row/n/text()', query_to_xml(format('SELECT count(*) AS n FROM %I.%I', schemaname, tablename), false, true, '')))[1]::text
FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename;
'@
    docker @run stop api
    try {
        pg_dump @db -Fc -f "$backup/db.dump"
        psql -X -tA -v ON_ERROR_STOP=1 @db -f "$backup/counts.sql" -o "$backup/counts.txt"
        docker run --rm --pull never --network none --user 0 -v dershane_private_uploads:/from:ro -v "${backup}:/to" "dershane-api:$env:RELEASE" tar --numeric-owner -czf /to/private_uploads.tgz -C /from .
    } finally { docker @run start api }
    $hashes = Get-ChildItem $backup -File | ForEach-Object { "$((Get-FileHash $_).Hash)  $($_.Name)" }
    Set-Content "$backup/SHA256SUMS" $hashes
    psql -X -tA @db -c "select distinct 'Tablo sahibi: ' || tableowner from pg_tables where schemaname = 'public'"
    "Yedek: $backup"
}
```

Klasörü şifreli bir kanalla taşıyın. Anahtarlar (`FERNET_KEY`, `HMAC_INDEX_KEY`, `ENCRYPTION_KEY`) bu yedekte yoktur, ayrı saklanan yedekten gelir. Anahtar yedeği yoksa T.C. kimlik numarası, telefon ve posta parolaları açılamaz.

## 2. Yalıtılmış hedef

- Canlı sistemin çalışmadığı ayrı bir bilgisayar veya sanal makine kullanın. Compose proje adı, ağı ve birim adları sabittir, aynı makinede canlı sistemle çakışır.
- İmajları hazırladıktan sonra makinenin **dışarı çıkışını kapatın**. Kopya, kurumların kendi posta hesaplarını ve cihaz anahtarlarını taşır.
- Yeni bir PostgreSQL 17 kümesi kurun (UTF-8, kaynakla aynı dil ayarı, `postgresql17-contrib` paketiyle). Yedek `btree_gist` eklentisini ister, sunucuda yoksa `pg_restore` ilk adımda durur. Roller küme geneline ait olduğu için canlı kümeyi kullanmayın. Yönetici rolü, 1. adımda yazan tablo sahibiyle **aynı adda** ve superuser olmalı.
- Yedeği alan sürümün `api` ve `web` imajlarını `docker save` ve `docker load` ile taşıyın.
- README'deki kabuk hazırlığı ve yapılandırma dosyaları adımlarını bu makinede uygulayın. `$db` hedefi göstermeli ve veritabanı adı `dershane_tatbikat` olmalı. Aşağıdaki bloklar başka adda durur.
- `runtime.env`: `SITE_ADDRESS='localhost'`, üç veri anahtarı yedekten, `SECRET_KEY` yeni üretilmiş haliyle kalır. Böylece canlı oturumlar kopyada geçmez. `MAIL_*` ve `compose.firebase.yaml` **eklemeyin**.
- `DATABASE_URL` ve `MIGRATION_DATABASE_URL` hedef makinenin konteynerden erişilen adresini gösterir.

Boş veritabanını oluşturun:

```powershell
createdb -h HEDEF_SUNUCU -U YONETICI -T template0 -E UTF8 dershane_tatbikat
```

## 3. Roller

`psql -X @db` ile bağlanıp aşağıdakini çalıştırın. Rol zaten varsa hata verir: küme taze değildir, durun. Parola `DATABASE_URL` içindekiyle aynı olmalı.

Burada `migrations/setup_runtime.sql` kullanmayın. O betiğin varsayılan izinleri geri yüklemeden önce kurulursa `dershane_app`, kapalı olması gereken `alembic_version` tablosuna da yetki alır. Tablo, işlev ve varsayılan izinler yedekten gelir.

```sql
BEGIN;
CREATE ROLE dershane_app NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION NOINHERIT;
CREATE ROLE dershane_lookup NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION NOINHERIT;
REVOKE CONNECT, TEMPORARY ON DATABASE dershane_tatbikat FROM PUBLIC;
GRANT CONNECT ON DATABASE dershane_tatbikat TO dershane_app;
SET LOCAL password_encryption = 'scram-sha-256';
\password dershane_app
ALTER ROLE dershane_app LOGIN;
COMMIT;
```

## 4. Geri yükleme

Yalnız kendi aldığınız ve özeti tutan yedeği yükleyin: superuser ile geri yükleme, dosyadaki komutları çalıştırır. `--no-owner`, `--no-acl` ve `--clean` **kullanmayın**. İlk ikisi giriş işlevlerinin sahibini ve izinlerini bozar, üçüncüsü var olan nesneleri siler. Tek işlem kullanıldığı için hata olursa hedef boş kalır.

```powershell
& {
    $ErrorActionPreference = 'Stop'; $PSNativeCommandUseErrorActionPreference = $true
    if ($db -notcontains 'dershane_tatbikat') { throw 'Hedef yalıtılmış tatbikat veritabanı değil.' }
    $backup = 'YEDEK_KLASORU'
    foreach ($line in Get-Content "$backup/SHA256SUMS") {
        $hash, $name = $line -split '  ', 2
        if ((Get-FileHash "$backup/$name").Hash -ne $hash) { throw "Özet uyuşmuyor: $name" }
    }
    $tables = psql -X -tA @db -c "select count(*) from pg_tables where schemaname not in ('pg_catalog', 'information_schema')"
    if ($tables -ne '0') { throw 'Veritabanı boş değil.' }
    pg_restore @db --single-transaction "$backup/db.dump"

    $counts = @(psql -X -tA -v ON_ERROR_STOP=1 @db -f "$backup/counts.sql")
    if (Compare-Object @(Get-Content "$backup/counts.txt") $counts) { throw 'Satır sayıları yedekle aynı değil.' }

    psql -X -v ON_ERROR_STOP=1 @db -c @'
SELECT 'roller' AS denetim, count(*) = 2 AND NOT bool_or(rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb) AS tamam
  FROM pg_roles WHERE rolname IN ('dershane_app', 'dershane_lookup')
UNION ALL SELECT 'lookup oturum acamaz', NOT rolcanlogin FROM pg_roles WHERE rolname = 'dershane_lookup'
UNION ALL SELECT 'satir guvenligi', bool_and(relrowsecurity AND relforcerowsecurity) FROM pg_class
  WHERE relnamespace = 'public'::regnamespace AND relkind IN ('r', 'p') AND relname <> 'alembic_version'
UNION ALL SELECT 'uygulama tablo sahibi degil', NOT EXISTS (SELECT FROM pg_tables WHERE tableowner = 'dershane_app')
UNION ALL SELECT 'surum tablosu kapali', NOT has_table_privilege('dershane_app', 'public.alembic_version', 'SELECT, INSERT, UPDATE, DELETE')
UNION ALL SELECT 'giris islevleri', count(*) = 3 AND bool_and(prosecdef AND proowner = 'dershane_lookup'::regrole
    AND has_function_privilege('dershane_app', oid, 'EXECUTE') AND NOT has_function_privilege('public', oid, 'EXECUTE'))
  FROM pg_proc WHERE pronamespace = 'public'::regnamespace AND proname IN ('login_tenants', 'tenant_for_host', 'search_institutions');
'@
}
```

Bütün satırlar `t` olmalı.

## 5. Anahtar denetimi ve bildirimleri kapatma

Önce anahtarları sınayın. Betik yalnız sayı yazar, değer yazmaz.

```powershell
$env:RELEASE = 'YEDEGIN_SURUMU'
@'
import asyncio

from sqlalchemy import text

from backend.app.core.encryption import cipher_suite
from backend.app.database import engine
from backend.app.security import _fernet, hash_tc_no


def opened(cipher, value):
    try:
        return cipher.decrypt(value.encode()).decode()
    except Exception:
        return None


async def main():
    async with engine.connect() as db:
        phones = (await db.scalars(text("SELECT phone FROM users WHERE phone <> ''"))).all()
        mail = (await db.scalars(text("SELECT smtp_password FROM tenants WHERE smtp_password <> ''"))).all()
        numbers = (await db.execute(text("SELECT tc_no, tc_no_hash FROM users WHERE tc_no <> ''"))).all()
    await engine.dispose()
    results = {
        "ENCRYPTION_KEY": [opened(cipher_suite, value) is not None for value in [*phones, *mail]],
        "FERNET_KEY": [opened(_fernet, value) is not None for value, _ in numbers],
        "HMAC_INDEX_KEY": [hash_tc_no(opened(_fernet, value) or "") == digest for value, digest in numbers],
    }
    for name, checks in results.items():
        print(f"{name}: {len(checks)} kayıt, {checks.count(False)} başarısız")


asyncio.run(main())
'@ | docker @admin run --rm -T migrate python -
```

Başarısız sayısı 0 olmalı. Değilse anahtar yanlıştır veya kaynakta zaten açılamayan eski kayıt vardır, nedenini bulmadan ilerlemeyin. 0 kayıt anahtarı kanıtlamaz.

Sonra, **uygulamayı başlatmadan önce**, kopyadaki gönderim hesaplarını ve cihaz anahtarlarını silin:

```powershell
& {
    $ErrorActionPreference = 'Stop'; $PSNativeCommandUseErrorActionPreference = $true
    if ($db -notcontains 'dershane_tatbikat') { throw 'Hedef yalıtılmış tatbikat veritabanı değil.' }
    psql -X -v ON_ERROR_STOP=1 --single-transaction @db -c @'
UPDATE tenants SET smtp_server = NULL, smtp_port = NULL, smtp_username = NULL, smtp_password = NULL, smtp_from_email = NULL;
UPDATE users SET fcm_token = NULL;
DELETE FROM device_tokens;
'@
    $left = psql -X -tA @db -c "select (select count(*) from device_tokens) + (select count(*) from users where fcm_token is not null) + (select count(*) from tenants where coalesce(smtp_server, smtp_username, smtp_password, smtp_from_email, smtp_port::text) is not null)"
    if ($left -ne '0') { throw 'Gönderim bilgisi kaldı. Uygulamayı başlatmayın.' }
}
```

## 6. Ödev dosyaları ve logolar, ilk açılış

```powershell
& {
    $ErrorActionPreference = 'Stop'; $PSNativeCommandUseErrorActionPreference = $true
    if ($db -notcontains 'dershane_tatbikat') { throw 'Hedef yalıtılmış tatbikat veritabanı değil.' }
    if (Test-Path "$conf/compose.firebase.yaml") { throw 'Firebase bağlantısını kaldırın.' }
    if (Select-String -Path "$conf/runtime.env" -Pattern '^\s*MAIL_') { throw 'MAIL_ değerlerini kaldırın.' }
    $backup = 'YEDEK_KLASORU'
    $image = "dershane-api:$env:RELEASE"
    docker @run create --no-build --pull never api
    $volume = 'dershane_private_uploads:/to'
    $found = docker run --rm --pull never --network none --user 0 -v $volume $image find /to -mindepth 1 -print -quit
    if ($found) { throw 'Yükleme birimi boş değil.' }
    docker run --rm --pull never --network none --user 0 -v $volume -v "${backup}:/from:ro" $image tar --numeric-owner -xpzf /from/private_uploads.tgz -C /to
    docker run --rm --pull never --network none --user 0 -v $volume -v "${backup}:/from:ro" $image tar --numeric-owner -dzf /from/private_uploads.tgz -C /to
    docker @admin run --rm migrate python -m alembic current --check-heads
    docker @run up -d --no-build --pull never
}
```

İkinci `tar` açılan dosyaları arşivle karşılaştırır, fark varsa durur.

## 7. Doğrulama

1. `curl.exe -k -sSi https://localhost/health` ve `/ready` 200 vermeli.
2. Hedef PostgreSQL'i durdurun: `/health` 200, `/ready` 503. Yeniden başlatın: `/ready` 200.
3. `dershane_app` ile bağlanıp `SELECT current_user, count(*) FROM users` çalıştırın. Kurum seçilmediği için sayı 0 olmalı.
4. Kendi hesabınızla girin. Öğrenci, taksit ve yoklama kayıtlarını kaynakla karşılaştırın. Bir ödev PDF'ini indirin, kurum logosunun göründüğünü denetleyin.
5. Kurum Ayarları'nda posta hesabının boş olduğunu görün. Gerçek teslim denemesini burada yapmayın, README'deki "Bildirim teslim kanıtı" bölümünü ayrı ortamda izleyin.
6. Yedeğin alındığı saati ve kurtarmanın toplam süresini yazın. Kabul edilebilir veri kaybı ve kesinti süresi bunlarla değerlendirilir.

## 8. Geri dönüş

- **Tatbikatta** canlı sistem değişmez. Hata olursa hedefi silip 2. adımdan başlayın. Bitince makineyi, veritabanını, birimi ve taşınan yedek kopyasını silin: hepsi kişisel veri içerir.
- **Gerçek felakette** de yeni bir hedefe yükleyin, eski veritabanını ve birimi silmeyin. İki sistem aynı anda yazma kabul etmemeli: önce eski `api` durur, sonra adres yenisine geçer. Sorun çıkarsa yenisini durdurup eski adrese dönün. Arada yeni sisteme yazılanlar kendiliğinden eskisine taşınmaz.
- Gönderim hesaplarını silme adımını gerçek geçişte de uygulayın. Doğrulama bitince müdürler posta hesabını yeniden girer, cihazlar yeniden kaydolur.
