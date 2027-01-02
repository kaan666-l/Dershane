# Yedek ve kurtarma

Otomatik yedek [backup.py](backup.py) ile alınır. Aşağıdaki numaralı adımlar yedeğin yeni bir ortama nasıl açılacağını anlatır.

## Hedefler

| | Öneri | Neye dayanır |
|---|---|---|
| En fazla veri kaybı | 12 saat | Günde üç yedek (03:15, 13:15, 19:15), en uzun ara 10 saat |
| En fazla kesinti | 4 saat | Yeni sunucuyu hazırlama, yedeği açma, doğrulama ve alan adını yönlendirme |
| Saklama | 35 gün | Silinen kişinin bilgisi yedeklerde en çok bu kadar kalır. En yeni üç yedek her durumda durur |

Bu değerler **öneridir**. Kurumun sorumlusu kabul etmeden hedef sayılmaz. Günlük kayıp kabul edilmiyorsa yedek sıklığını artırın: site yedek sırasında durmaz.

Ölçüm (02.01.2027, Windows, aynı bilgisayarda iki ayrı PostgreSQL 17 kümesi, sentetik veri): 2.060 kullanıcı, 9.552 satır ve 500 MB dosya 19,8 saniyede yedeklendi, ayrı kümeye 3,3 saniyede geri yüklenip denetlendi. Gerçek sunucudaki süre disk ve ağa bağlıdır, orada yeniden ölçülmeli.

## Otomatik yedek

Her yedek tek bir şifreli dosyadır: veritabanı dökümü, yüklenen dosyalar ve her tablonun satır sayısı ile içerik özeti. Sunucuda yalnız **açık anahtar** durur, sunucuyu ele geçiren kişi eski yedekleri okuyamaz. Yedek bitince diskten geri okunur, özeti tutmazsa yedek sayılmaz.

Gerekenler: Python 3.12 veya üstü, `psql`, `pg_dump` ve `pg_restore` 17, `cryptography` paketi.

```bash
python3 -m venv /opt/dershane-yedek
/opt/dershane-yedek/bin/pip install --only-binary=:all: cryptography==50.0.1
install -m 0644 deploy/backup.py /opt/dershane-yedek/backup.py
```

1. Anahtar çiftini **sunucuda değil**, kurtarmayı yapacak kişinin bilgisayarında üretin: `python backup.py keys yedek-anahtari`. Sunucuya yalnız `dershane-yedek.pub` gider. `dershane-yedek.key` kaybolursa hiçbir yedek açılamaz, iki ayrı güvenli yerde saklayın.
2. Uygulamanın `SECRET_KEY`, `FERNET_KEY`, `HMAC_INDEX_KEY` ve `ENCRYPTION_KEY` değerleri yedeğe **girmez**. `runtime.env` dosyasını da aynı biçimde, yedeklerden ayrı bir yerde saklayın. Bu anahtarlar olmadan T.C. kimlik numarası, telefon ve posta parolaları açılamaz.
3. İki hedef klasör hazırlayın. İkincisi başka bir makinede veya başka bir diskte olmalı (bağlanmış ağ klasörü yeterlidir). Her birine bağlıyken boş bir `dershane-yedek-hedefi` dosyası koyun. Disk bağlı değilse bu dosya görünmez ve yedek yanlış yere yazılmadan hata verir.
4. Veritabanı parolasını komuta yazmayın. `root` için `0600` izinli bir `.pgpass` kullanın. Rol satır güvenliğini aşabilmeli, yoksa yedek başlamaz.

`/etc/systemd/system/dershane-yedek.service`:

```ini
[Unit]
Description=Dershane yedegi
After=network-online.target

[Service]
Type=oneshot
Environment=PGHOST=VERITABANI_SUNUCUSU PGUSER=YONETICI PGDATABASE=VERITABANI PGPASSFILE=/root/.pgpass PGSSLMODE=verify-full
ExecStart=/opt/dershane-yedek/bin/python /opt/dershane-yedek/backup.py take \
    --files /var/lib/docker/volumes/dershane_private_uploads/_data \
    --to /srv/dershane-yedek --to /mnt/ikinci-yer/dershane-yedek \
    --public /etc/dershane/dershane-yedek.pub --keep-days 35
```

`/etc/systemd/system/dershane-yedek.timer`:

```ini
[Timer]
OnCalendar=*-*-* 03,13,19:15:00
Persistent=true

[Install]
WantedBy=timers.target
```

```bash
systemctl daemon-reload && systemctl enable --now dershane-yedek.timer
systemctl start dershane-yedek.service && cat /srv/dershane-yedek/status.json
```

Son durum `status.json` dosyasındadır: son başarılı yedeğin saati, boyutu, süresi ve varsa hata. İçinde kişisel veri yoktur.

### Silinenler listesi

Verileri silinen kişi, silmeden önce alınan yedekte hâlâ durur. O yedek geri yüklenirse kişi geri gelmesin diye her silme, yedek klasörlerindeki `silinenler.jsonl` dosyasına da yazılır. Dosyada yalnız anlamsız kimlik numaraları, tarih ve silinen veri türleri bulunur, ad veya adres bulunmaz. Dosya hiçbir zaman kısalmaz, eski yedeklerle birlikte silmeyin.

`take` her yedekte listeyi günceller. İki yedek arasındaki silmeler de kaybolmasın diye listeyi ayrıca beş dakikada bir güncelleyin. `/etc/systemd/system/dershane-silinenler.service`, yedek servisiyle aynıdır, yalnız son satırı değişir:

```ini
ExecStart=/opt/dershane-yedek/bin/python /opt/dershane-yedek/backup.py erased --to /srv/dershane-yedek --to /mnt/ikinci-yer/dershane-yedek
```

`/etc/systemd/system/dershane-silinenler.timer`:

```ini
[Timer]
OnCalendar=*:0/5
Persistent=true

[Install]
WantedBy=timers.target
```

```bash
systemctl daemon-reload && systemctl enable --now dershane-silinenler.timer
```

## Otomatik geri yükleme provası

Ayda bir ve her büyük güncellemeden sonra, anahtarın bulunduğu bilgisayarda, canlı sunucudan **ayrı** bir PostgreSQL 17 ile çalıştırın:

```bash
PGHOST=localhost PGUSER=YONETICI PGDATABASE=postgres python backup.py verify --from YEDEK_KLASORU --private dershane-yedek.key
```

Komut en yeni yedeği açar, geçici bir veritabanına yükler ve siler. Denetledikleri: bütün tabloların satır sayısı ve içerik özeti, sürüm, satır güvenliği, rol yetkileri, giriş işlevleri, kurum seçilmeden kayıt görünmemesi ve kaydı olan dosyaların eksiksizliği. Hepsi `GEÇTİ` olmalı. Canlı sunucuda çalıştırılırsa durur. Yöneticinin adı, canlıdaki tablo sahibiyle aynı olmalı.

Gerçek kurtarmada yedeği boş bir klasöre açın, sonra 2. adımdan devam edin:

```bash
python backup.py open --from YEDEK_DOSYASI --private dershane-yedek.key --to BOS_KLASOR
```

`BOS_KLASOR` içinde `db.dump`, `manifest.json` ve `files/` oluşur. Bu yolda 4. adımdaki `SHA256SUMS` ve `counts.txt` karşılaştırmaları yapılmaz, çünkü aynı denetimi `verify` yapar. 6. adımda `private_uploads.tgz` yerine `files/` içeriği birime kopyalanır ve sahibi 10001:10001 yapılır. Klasör açık kişisel veri taşır, iş bitince silin.

# Yedekten kurtarma tatbikatı

Yedeği yalnız **taze ve yalıtılmış** bir ortama geri yükler. Çalışan veritabanının veya yükleme biriminin üzerine yazmaz. Komutlar [README.md](README.md) içindeki kabuk hazırlığını kullanır.

Kurtarma akışı 30.12.2026'da Windows'ta, Docker olmadan, iki taze yerel PostgreSQL 17 kümesi ve sentetik veriyle denendi. Yedek ve geri yükleme ayrıca geçici bir Linux sanal makinesinde Docker ile denendi. Bloklar birebir çalıştırılmadı. Kapsam README'deki "Doğrulanmayanlar" bölümünde yazar.

## 1. Elle yedek (canlı sunucu)

Otomatik yedek kuruluysa bu adım gerekmez. Veritabanı ve dosyalar aynı ana ait olsun diye `api` yedek süresince durur. `YONETICI` satır güvenliğini aşabilen rol olmalı.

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
    $erased = 'YEDEK_KLASORU/silinenler.jsonl'  # Yedeğin içinde değil, yanındadır. En yeni kopyayı kullanın.
    if (Test-Path $erased) { Get-Content $erased | docker @run run --rm -T --no-deps api python -m backend.app.reapply_erasures }
    elseif ((Read-Host 'Silinenler listesi yok. Bu kurulumda hiç veri silinmediyse EVET yazın') -cne 'EVET') { throw 'Listeyi bulun.' }
    docker @run up -d --no-build --pull never
}
```

İkinci `tar` açılan dosyaları arşivle karşılaştırır, fark varsa durur.

`reapply_erasures`, yedekten sonra silinmiş kişileri kopyadan yeniden siler ve yalnız sayı yazar. **Site bundan önce açılmaz.** İkinci kez çalıştırmak bir şey değiştirmez. Yedek bu komutu tanımayan eski bir sürümdense önce sürümü güncelleyin, sonra listeyi uygulayın.

## 7. Doğrulama

1. `curl.exe -k -sSi https://localhost/health` ve `/ready` 200 vermeli. Silinenler listesi varsa `reapply_erasures` çıktısındaki sayı, listedeki satır sayısıyla aynı olmalı.
2. Hedef PostgreSQL'i durdurun: `/health` 200, `/ready` 503. Yeniden başlatın: `/ready` 200.
3. `dershane_app` ile bağlanıp `SELECT current_user, count(*) FROM users` çalıştırın. Kurum seçilmediği için sayı 0 olmalı.
4. Kendi hesabınızla girin. Öğrenci, taksit ve yoklama kayıtlarını kaynakla karşılaştırın. Bir ödev PDF'ini indirin, kurum logosunun göründüğünü denetleyin.
5. Kurum Ayarları'nda posta hesabının boş olduğunu görün. Gerçek teslim denemesini burada yapmayın, README'deki "Bildirim teslim kanıtı" bölümünü ayrı ortamda izleyin.
6. Yedeğin alındığı saati ve kurtarmanın toplam süresini yazın. Kabul edilebilir veri kaybı ve kesinti süresi bunlarla değerlendirilir.

## 8. Geri dönüş

- **Tatbikatta** canlı sistem değişmez. Hata olursa hedefi silip 2. adımdan başlayın. Bitince makineyi, veritabanını, birimi ve taşınan yedek kopyasını silin: hepsi kişisel veri içerir.
- **Gerçek felakette** de yeni bir hedefe yükleyin, eski veritabanını ve birimi silmeyin. İki sistem aynı anda yazma kabul etmemeli: önce eski `api` durur, sonra adres yenisine geçer. Sorun çıkarsa yenisini durdurup eski adrese dönün. Arada yeni sisteme yazılanlar kendiliğinden eskisine taşınmaz.
- Gönderim hesaplarını silme adımını gerçek geçişte de uygulayın. Doğrulama bitince müdürler posta hesabını yeniden girer, cihazlar yeniden kaydolur.
