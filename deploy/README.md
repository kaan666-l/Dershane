# Kurulum ve işletim

Üç parça var: `web` (Caddy ve derlenmiş arayüz), `api` (Uvicorn) ve yalnız elle çalışan `migrate`. PostgreSQL 17 dışarıdan sağlanır. İnternete yalnız `web` açılır (80 ve 443).

Konteyner adımları geçici bir Linux sanal makinesinde denendi, gerçek bir sunucuda henüz çalıştırılmadı. Sondaki "Doğrulanmayanlar" bölümüne bakın.

## Gerekenler

- linux/amd64 sunucu, Docker Engine ve Compose v2. Docker Desktop yalnız deneme içindir: gerçek istemci adresini gizleyebilir, o zaman giriş sınırı bütün kullanıcılara ortak işler.
- PowerShell 7.4 veya üstü (`pwsh`), Linux'ta da. Eski sürümler başarısız harici komutta durmaz.
- Sunucuya yönlenmiş alan adı ve dışarıdan erişilen 80 ile 443. Caddy sertifikayı kendisi alır ve yeniler.
- Sunucudan erişilen PostgreSQL 17. Komutların çalıştığı bilgisayarda `psql` ve `pg_dump` 17.
- Veritabanı sunucusunda `btree_gist` eklentisi. Alpine ve RHEL türevlerinde ayrı pakettedir: `postgresql17-contrib`. Debian ve Ubuntu'nun PostgreSQL 17 paketi eklentiyi içerir. Eklentiyi ilk geçiş kendisi açar, veritabanının sahibi olan rol yeterlidir. Dosya sunucuda yoksa geçiş hiçbir tablo oluşturmadan durur ve paketin adını yazar.
- Boş `172.30.14.0/28` ağı. Çakışırsa `compose.yaml` içindeki `x-caddy-ip`, `subnet`, `gateway` ve `ip_range` değerlerini birlikte değiştirin.

## Değişkenler

| Ad | Yer | Açıklama |
|---|---|---|
| `RELEASE` | kabuk | İmaj etiketi. Her sürümde yeni değer, geri dönüş buna dayanır |
| `REVISION` | kabuk | İmaja yazılan Git kaydı. Kurulum blokları kendisi doldurur |
| `SITE_ADDRESS` | runtime.env | `http://` yazmadan alan adı. Birden çoksa `a.example.com, b.example.com` |
| `DATABASE_URL` | runtime.env | `postgresql+asyncpg://dershane_app:...`, yalnız kısıtlı rol |
| `SECRET_KEY` | runtime.env | Oturum imzası. Değişirse herkes yeniden giriş yapar |
| `FERNET_KEY` | runtime.env | T.C. kimlik numarası şifrelemesi |
| `HMAC_INDEX_KEY` | runtime.env | T.C. kimlik numarası arama özeti |
| `ENCRYPTION_KEY` | runtime.env | Telefon ve kurum posta parolası şifrelemesi |
| `MAIL_USERNAME`, `MAIL_PASSWORD`, `MAIL_SERVER`, `MAIL_PORT`, `MAIL_FROM` | runtime.env | İsteğe bağlı sistem postası |
| `RATE_LIMIT_STORAGE` | runtime.env | İsteğe bağlı. Tek sunucuda `file`, birden çok API sunucusunda `database` |
| `FILE_SCANNER` | runtime.env | İsteğe bağlı. Virüs tarayıcısının adresi, örneğin `clamav:3310`. Boşsa tarama yapılmaz |
| `STORAGE_LIMIT_MB` | runtime.env | İsteğe bağlı. Bir kurumun toplam dosya alanı, varsayılan 10240 |
| `API_UPSTREAM` | runtime.env | İsteğe bağlı. Birden çok API sunucusunda adresler, boşlukla ayrılır |
| `MIGRATION_DATABASE_URL` | migrate.env | Tabloların sahibi olan yönetici rolü. Yalnız `migrate` alır |

Var olan bir veritabanını taşıyorsanız **eski anahtarları aynen kullanın**. Yeni anahtarla eski şifreli alanlar açılmaz. `ENCRYPTION_KEY` daha önce hiç tanımlanmadıysa uygulama her açılışta geçici anahtar üretmiştir, o dönemde yazılan telefon ve posta parolaları kurtarılamaz ve yeniden girilmelidir.

Parolada özel karakter varsa adres içinde URL kodlamasıyla yazın. Değerleri tek tırnak içine alın, yoksa Compose `$` işaretini yorumlar.

## Kabuk hazırlığı

Her yeni pencerede, proje kökünde önce bunu çalıştırın. Büyük harfli yer tutucuları doldurun, parola yazmayın.

Kabuktaki değişkenler `--env-file` değerlerinin önüne geçer. Bu yüzden blok, çakışan bir değişken bulursa yalnız adını yazıp durur. Değişkeni kaldırıp yeni pencere açın.

```powershell
$run = $admin = $db = $null
& {
    $ErrorActionPreference = 'Stop'
    if ($PSVersionTable.PSVersion -lt '7.4') { throw 'PowerShell 7.4 veya üstü gerekir.' }
    if (-not (Test-Path compose.yaml)) { throw 'Proje kökünde çalıştırın.' }
    $dirty = (Get-ChildItem env:).Name -match '^(SITE_ADDRESS|(MIGRATION_)?DATABASE_URL|SECRET_KEY|FERNET_KEY|HMAC_INDEX_KEY|ENCRYPTION_KEY|RATE_LIMIT_STORAGE|API_UPSTREAM|FILE_SCANNER|STORAGE_LIMIT_MB|MAIL_\w+|COMPOSE_\w+)$'
    if ($dirty) { throw "Kabukta tanımlı: $($dirty -join ', ')" }

    $global:conf = Join-Path $HOME 'dershane-deploy'
    $files = @('-f', 'compose.yaml')
    if (Test-Path "$conf/compose.ca.yaml") {
        $files += '-f', "$conf/compose.ca.yaml"
        $env:PGSSLMODE = 'verify-full'
        $env:PGSSLROOTCERT = "$conf/db-ca.crt"
    }
    if (Test-Path "$conf/compose.firebase.yaml") { $files += '-f', "$conf/compose.firebase.yaml" }

    # Klasör zaten varsa veya izin ayarlanamazsa durur.
    function global:New-PrivateDir($path) {
        $ErrorActionPreference = 'Stop'; $PSNativeCommandUseErrorActionPreference = $true
        New-Item -ItemType Directory $path | Out-Null
        if ($IsWindows) {
            $sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
            icacls $path /inheritance:r /grant:r "*${sid}:(OI)(CI)F" | Out-Null
        } else { chmod 700 $path }
    }

    $global:db = '-h', 'VERITABANI_SUNUCUSU', '-U', 'YONETICI', '-d', 'VERITABANI'
    $global:admin = @('compose') + $files + @('--env-file', "$conf/runtime.env", '--env-file', "$conf/migrate.env")
    $global:run = @('compose') + $files + @('--env-file', "$conf/runtime.env")
}
```

Sonraki blokları teker teker çalıştırın. Blok hata verirse durur, nedeni çözmeden sonrakine geçmeyin. `config` komutunu `--quiet` olmadan çalıştırmayın, sırları ekrana yazar.

## Yapılandırma dosyaları (yalnız yeni kurulum)

Dosyalar deponun dışında durur ve yalnız dağıtım hesabı okuyabilir. Klasör izni ayarlanamazsa anahtar üretilmez. Sırlar yalnız bu dosyaya yazılır, ekrana veya kabuk değişkenine çıkmaz.

```powershell
& {
    $ErrorActionPreference = 'Stop'
    if (-not $run) { throw 'Önce kabuk hazırlığını çalıştırın.' }
    New-PrivateDir $conf

    function New-Key {
        $bytes = [Security.Cryptography.RandomNumberGenerator]::GetBytes(32)
        [Convert]::ToBase64String($bytes).Replace('+', '-').Replace('/', '_')
    }
    $lines = @("SITE_ADDRESS=''", "DATABASE_URL=''")
    $lines += 'SECRET_KEY', 'FERNET_KEY', 'HMAC_INDEX_KEY', 'ENCRYPTION_KEY' | ForEach-Object { "$_='$(New-Key)'" }
    Set-Content "$conf/runtime.env" $lines -Encoding ascii
    Set-Content "$conf/migrate.env" "MIGRATION_DATABASE_URL=''" -Encoding ascii
}
```

Alan adını ve iki veritabanı adresini düzenleyiciyle doldurun. Anahtarların şifreli bir yedeğini veritabanı yedeğinden ayrı yerde saklayın.

### Uzak PostgreSQL bağlantısı

Sağlayıcının CA sertifikasını bağlayın ve iki adresin sonuna `?ssl=verify-full` ekleyin. Bu ayar sertifikayı ve sunucu adını doğrular, adresteki ad sertifikadakiyle aynı olmalı. Var olan `?ssl=require` kurulumları çalışmayı sürdürür, ama yalnız şifreler ve sunucunun kimliğini doğrulamaz.

```powershell
& {
    $ErrorActionPreference = 'Stop'; $PSNativeCommandUseErrorActionPreference = $true
    if (-not $run) { throw 'Önce kabuk hazırlığını çalıştırın.' }
    Copy-Item 'CA_DOSYASI' "$conf/db-ca.crt"
    if (-not $IsWindows) { chmod 644 "$conf/db-ca.crt" }   # konteyner hesabı okuyabilmeli
    Set-Content "$conf/compose.ca.yaml" @(
        'services:'
        '  api: &ca'
        '    volumes:'
        '      - type: bind'
        "        source: '$conf/db-ca.crt'"
        '        target: /home/dershane/.postgresql/root.crt'
        '        read_only: true'
        '  migrate: *ca'
    )
}
```

Ardından kabuk hazırlığını yeniden çalıştırın. `psql` ve `pg_dump` da aynı doğrulamayı kullanır.

## Sürüm hazırlama

Test raporu, sürüm etiketi ve çalışan uygulama **aynı Git kaydına** ait olmalı.

1. Değişiklik `etut-yoklama` dalına gönderilince GitHub'da "Sürüm denetimi" başlar ([surum.yml](../.github/workflows/surum.yml)). Sırasıyla testleri, lint ve derlemeyi, bilinen paket açıklarını ve aşağıdaki sürüm provasını çalıştırır. Kurulum yapmaz, imaj yayınlamaz.
2. Dört iş de yeşilse o kaydı etiketleyin ve etiketi gönderin. Denetim etiket için yeniden çalışır, `test-raporu` ve `surum-kaydi` dosyaları bu kaydın numarasıyla saklanır.

   ```powershell
   git tag -a v2027.01.02 -m "Sürüm 2027.01.02"
   git push origin v2027.01.02
   ```
3. Sunucuda yalnız etiketi kurun: `git fetch --tags` ve `git checkout --detach v2027.01.02`. Aşağıdaki bloklar kaydedilmemiş değişiklik bulursa durur ve imaja Git kaydını yazar.

**Sürüm provası** ([rehearsal.sh](rehearsal.sh)) boş bir Linux makinesinde eski sürümü kurar, sentetik kurumu HTTPS üzerinden doldurur, site açıkken yedek alır, yeni sürüme geçer, konteynerleri yeniden oluşturur, yedeği ayrı sunucuda dener ve eski sürüme döner. Öğrenci, yoklama, taksit ve iki PDF her adımda karşılaştırılır. Kendi deneme makinenizde de çalışır, Dershane kurulu bir makinede durur:

```bash
sudo bash deploy/rehearsal.sh ESKI_SURUM
```

## İlk kurulum

Yalnız boş veritabanı içindir, tablo bulursa durur. Dolu bir veritabanında önce yedek alın ve geçişi ayrı bir kopyada deneyin.

```powershell
& {
    $ErrorActionPreference = 'Stop'; $PSNativeCommandUseErrorActionPreference = $true
    if (-not $run) { throw 'Önce kabuk hazırlığını çalıştırın.' }
    $env:RELEASE = 'ILK_SURUM'   # örnek: v2027.01.02
    if (git status --porcelain) { throw 'Kaydedilmemiş değişiklik var. Temiz bir sürüm etiketinden kurun.' }
    $env:REVISION = git rev-parse HEAD
    docker @admin config --quiet
    $tables = psql -X -tA @db -c "select count(*) from pg_tables where schemaname not in ('pg_catalog', 'information_schema')"
    if ($tables -ne '0') { throw 'Veritabanı boş değil.' }
    $gist = psql -X -tA @db -c "select count(*) from pg_available_extensions where name = 'btree_gist'"
    if ($gist -ne '1') { throw 'Veritabanı sunucusuna postgresql17-contrib paketini kurun.' }
    docker @run build
    docker @admin run --rm migrate python -m alembic upgrade fb98e4a2173c
}
```

[PRELAUNCH_CHECKLIST.md](../PRELAUNCH_CHECKLIST.md) içindeki PUBLIC izinleri ve `pg_hba.conf` maddelerini tamamlayın. Sonra rolü kurun. Betik `dershane_app` parolasını sorar ve rol zaten varsa durur. Aynı parola `DATABASE_URL` içinde olmalı.

```powershell
psql -X -v ON_ERROR_STOP=1 @db -f migrations/setup_runtime.sql
```

Betik `COMMIT` ile bittiyse devam edin. Şema güncel değilse `--check-heads` hata verir ve uygulama açılmaz.

```powershell
& {
    $ErrorActionPreference = 'Stop'; $PSNativeCommandUseErrorActionPreference = $true
    if (-not $run) { throw 'Önce kabuk hazırlığını çalıştırın.' }
    docker @admin run --rm migrate
    docker @admin run --rm migrate python -m alembic current --check-heads
    docker @run up -d --no-build --pull never
}
```

## Güncelleme

Yeni imajlar site açıkken derlenir. Veritabanı ve yüklemeler aynı ana ait olsun diye `api` yedekten önce durur. Her çalıştırma yeni bir yedek klasörü açar. `YONETICI` satır güvenliğini aşabilen bir rol olmalı, yoksa `pg_dump` hata verir.

```powershell
& {
    $ErrorActionPreference = 'Stop'; $PSNativeCommandUseErrorActionPreference = $true
    if (-not $run) { throw 'Önce kabuk hazırlığını çalıştırın.' }
    $old = 'CALISAN_SURUM'
    $new = 'YENI_SURUM'
    if (git status --porcelain) { throw 'Kaydedilmemiş değişiklik var. Temiz bir sürüm etiketinden kurun.' }
    $env:REVISION = git rev-parse HEAD
    docker image inspect "dershane-api:$old" "dershane-web:$old" | Out-Null
    docker volume inspect dershane_private_uploads | Out-Null
    if (docker image ls -q --filter "reference=dershane-*:$new") { throw 'Bu etiket kullanılmış. Yeni bir sürüm adı verin.' }

    $backup = Join-Path $HOME "dershane-backup/$(Get-Date -Format 'yyyyMMdd-HHmmss')-$([guid]::NewGuid().ToString('N'))"
    New-PrivateDir $backup
    try {
        $env:RELEASE = $new
        docker @admin config --quiet
        docker @run build
        docker @run stop api
        pg_dump @db -Fc -f "$backup/db.dump"
        docker run --rm --pull never --user 0 -v dershane_private_uploads:/from:ro -v "${backup}:/to" "dershane-api:$old" tar -czf /to/private_uploads.tgz -C /from .
    } catch {
        $env:RELEASE = $old
        docker @run start api
        throw
    }
    "Yedek: $backup"

    docker @admin run --rm migrate
    docker @admin run --rm migrate python -m alembic current --check-heads
    docker @run up -d --no-build --pull never
}
```

Derleme veya yedek başarısızsa eski `api` yeniden başlar ve şemaya dokunulmaz. Hata "Yedek:" satırından sonra çıktıysa `api` bilerek kapalı kalır. Nedeni çözün veya aşağıdaki geri dönüşe bakın.

Yedekler kişisel veri içerir. Şifreleyip sunucu dışında da saklayın. Zamanlanmış, şifreli yedek ve geri yükleme provası [recovery.md](recovery.md) içindedir.

## Geri dönüş

Önceki `dershane-api` ve `dershane-web` imajlarını silmeyin, `docker image prune -a` kullanmayın.

**Şema değişmediyse:**

```powershell
& {
    $ErrorActionPreference = 'Stop'; $PSNativeCommandUseErrorActionPreference = $true
    if (-not $run) { throw 'Önce kabuk hazırlığını çalıştırın.' }
    $env:RELEASE = 'ESKI_SURUM'
    docker image inspect "dershane-api:$env:RELEASE" "dershane-web:$env:RELEASE" | Out-Null
    docker @run up -d --no-build --pull never
}
```

**Şema değiştiyse:** Eski sürüm yeni şemayla çalışmayabilir. `alembic downgrade` yeni tablolardaki veriyi silebilir. Yedeği [recovery.md](recovery.md) ile yalıtılmış bir ortama geri yükleyip deneyin, sonra karar verin.

## Sağlık denetimi

| Adres | Anlamı | Yanıt |
|---|---|---|
| `/health` | Süreç istek alıyor. Veritabanına bakmaz | 200 |
| `/ready` | Uygulama rolü veritabanında sorgu çalıştırabiliyor | 200, en geç yaklaşık 2 saniyede 503 |

- Hazır izleme betiği, uyarı kanalları ve kabul denemesi [monitoring.md](monitoring.md) içindedir. Başka bir araç kullanıyorsanız onu `/ready` adresine bağlayın, bekleme süresi 5 saniye olsun. 503 nedeni yanıtta yazmaz. `docker @run logs api` içindeki istek kaydında yalnız hata sınıfı (`error`) görünür.
- Dolu bağlantı havuzu da 503 verir. Kesinti kimse sormadan başlayıp bittiyse ilk `/ready` eski bağlantıya rastlayıp bir kez 503 verebilir.
- Konteyner denetimi `/health` kullanır. `unhealthy` yalnız durum bilgisidir, Compose konteyneri bu yüzden yeniden başlatmaz.
- 200, e-posta veya push teslimini göstermez.

## Bildirim teslim kanıtı

Ayrı bir deneme ortamında, sentetik kurum ve size ait alıcılarla yapın. Geri yüklenmiş gerçek veriyle yapmayın. Otomatik testler dışarıya ileti göndermez, teslim kanıtı sayılmaz.

**E-posta:** İki yol ayrıdır, ikisini de deneyin: kurumun kendi hesabı (Kurum Ayarları'ndaki deneme iletisi) ve `MAIL_*` sistem hesabı (parola sıfırlama). Uygulamadaki başarı mesajı yalnız posta sunucusunun iletiyi kabul ettiğini gösterir. Kabul edilmeyenler **Kurum Ayarları > E-posta > Gönderim durumu** listesinde kişi ve nedeniyle görünür, sonradan geri dönenler gönderen hesabın gelen kutusuna düşer. Kanıt, iletinin alıcının gelen kutusunda görünmesi ve özgün başlıklarında alıcı sunucuya ait `Received` satırı ile SPF ve DKIM için `pass` sonucudur.

Sistem hesabı kurulmadıysa "Şifremi unuttum" kod göndermez ve bunu söyler. Müdür, kimliğinden emin olduğu kişiye öğrenci veya personel listesinden 24 saat geçerli, tek kullanımlık giriş kodu verir. Toplu aktarılan öğrenciler ilk şifrelerini de böyle belirler.

**Push:** İki koşul birlikte aranır: aşağıdaki dosya bağlı olmalı ve müdür **Veri envanteri** bölümünde mobil bildirimi "Açık" seçmeli. Google'ın kabul sayısı da teslim değildir, hiçbir cihaza ulaşmayan bildirim aynı listede görünür. Kanıt, bildirimin gerçek cihazda görünmesidir. Bunun için aynı Firebase projesine bağlı, cihaz anahtarını kaydeden bir mobil uygulama gerekir. Web arayüzü cihaz kaydetmez, bu yüzden mobil istemci hazır olana kadar bu madde **açık** kalır. İstemci hazır olunca sentetik öğrencinin ödevini eksik işaretleyin.

Kanıta tarih, ortam, sürüm ve gizlenmiş alıcı yazın. Parola, cihaz anahtarı ve tam adres yazmayın.

### Firebase dosyasını bağlama

Bu dosya mobil bildirimi açar. Bildirim metni ve cihaz adresi o andan sonra yurt dışına gider. Bağlamadan önce [kvkk.md](kvkk.md) içindeki yurt dışına aktarım bölümüne bakın.

Varsayılan kurulum bu dosyayı bağlamaz ve push kapalıdır. Dosya bağlansa da müdür açmadıkça hiçbir kurumun bildirimi gönderilmez ve cihaz adresi saklanmaz. Dosya imaja girmez. `FIREBASE_CREDENTIALS_PATH` mutlak yol olabilir; göreli ad proje kökünde ve `backend` klasöründe aranır, komutun çalıştığı klasöre bakılmaz. Dosya bulunamaz veya okunamazsa uygulama çalışmayı sürdürür ve kayda yol yazmadan uyarı düşer. Açmak için hizmet hesabı dosyasını depo dışındaki `$conf` klasörüne kopyalayın. Konteyner dosyayı salt okunur görür. Linux'ta konteyner hesabı (uid 10001) okuyabilsin diye dosya izni 644'tür, diğer kullanıcıları `$conf` klasörünün 700 izni engeller.

```powershell
& {
    $ErrorActionPreference = 'Stop'; $PSNativeCommandUseErrorActionPreference = $true
    if (-not $run) { throw 'Önce kabuk hazırlığını çalıştırın.' }
    Copy-Item 'HIZMET_HESABI_DOSYASI' "$conf/firebase.json"
    if (-not $IsWindows) { chmod 700 $conf; chmod 644 "$conf/firebase.json" }
    Set-Content "$conf/compose.firebase.yaml" @(
        'services:'
        '  api:'
        '    environment:'
        '      FIREBASE_CREDENTIALS_PATH: /run/firebase/service-account.json'
        '    volumes:'
        '      - type: bind'
        "        source: '$conf/firebase.json'"
        '        target: /run/firebase/service-account.json'
        '        read_only: true'
    )
}
```

Kabuk hazırlığını yeniden çalıştırın, `$env:RELEASE` değerini çalışan sürüme ayarlayın ve `docker @run up -d --no-build --pull never` komutunu verin. Kapatmak için `compose.firebase.yaml` dosyasını silip aynı adımları yineleyin. Dosya sızarsa anahtarı Google Cloud'da iptal edin.

## Telefonunu ve kurtarma kodlarını kaybeden müdür

Kurumda başka bir müdür varsa doğrulamayı **Öğretmenler** sayfasından o sıfırlar, sunucuda işlem gerekmez. Kurumun tek müdürü ikisini de kaybettiyse önce kimliğini telefon ve kurum kaydıyla doğrulayın, sonra veritabanında tabloların sahibi olan yönetici rolüyle çalıştırın. `kurum-kodu` ve `e-posta` yerine kişinin bilgilerini yazın:

```sql
BEGIN;
SELECT set_config('app.current_tenant_id', id::text, true) FROM tenants WHERE subdomain = 'kurum-kodu';
DELETE FROM second_factors USING users
WHERE users.id = second_factors.user_id AND users.tenant_id = second_factors.tenant_id
  AND users.tenant_id = current_setting('app.current_tenant_id')::uuid AND users.email = 'e-posta';
COMMIT;
```

Silinen satır sayısı 1 değilse `COMMIT` yerine `ROLLBACK` yazın. Kişi şifresiyle girer ve doğrulamayı yeniden kurar. Şifresini de unuttuysa önce giriş ekranından yeniler.

## Kalıcılık

- `private_uploads`: ödev PDF'leri ve logolar. `caddy_data`: sertifikalar. `docker compose down -v` ikisini de **siler**, kullanmayın.
- İstek sayaçları `RATE_LIMIT_STORAGE=file` iken `api` konteynerinin içindedir ve konteyner yenilenince sıfırlanır. Bu kipte `api` tek konteyner olarak kalmalı, kopyalar sayaçları paylaşmaz ve sınırlar kopya sayısı kadar gevşer.
- `RATE_LIMIT_STORAGE=database` iken sayaçlar veritabanındadır. Adresler okunur biçimde değil, `HMAC_INDEX_KEY` ile özetlenerek yazılır.

## Yüklenen dosyalar ve virüs taraması

Her dosya kaydedilmeden önce denetlenir ve reddedilen dosya diske hiç yazılmaz:

- PDF, uygulama sürecinden ayrı, parolaları görmeyen ve 10 saniyede kapatılan bir süreçte okunur. Aynı anda en çok iki dosya okunur.
- Betik, program başlatma, gömülü dosya veya açılış şifresi içeren PDF reddedilir. Açılınca aşırı büyüyen dosyalar da reddedilir.
- Bir kişi dakikada 20 dosya yükleyebilir. Kurumun toplam alanı `STORAGE_LIMIT_MB` kadardır.

Virüs taraması ayrıca ClamAV ister. ClamAV ücretsizdir, yaklaşık 3 GB bellek kullanır ve imza güncellemesi için internete çıkar:

```yaml
# compose.clamav.yaml
services:
  clamav:
    image: clamav/clamav:1.4
    networks: [app]
    volumes: [clamav_data:/var/lib/clamav]
    restart: unless-stopped
volumes:
  clamav_data:
```

Tarayıcı hazır olunca `runtime.env` dosyasına `FILE_SCANNER=clamav:3310` yazıp `api` servisini yenileyin. Bundan sonra:

- Tarayıcı yanıt vermezse yeni dosya kabul edilmez ve daha önce taranmamış dosya açılmaz. Uygulamanın geri kalanı çalışır.
- Tarama kurulmadan önce yüklenen PDF'ler ilk açılışta taranır. Zararlı bulunan dosya açılmaz, kaydı ve dosyası silinmez.
- `clamd` en az 10 MB dosya kabul etmeli (`StreamMaxLength`, varsayılanı yeterlidir). 3310 portunu dışarı açmayın.

Kurulumun tarama yapıp yapmadığı **Kurum Ayarları > Finans ve kullanım** sayfasında yazar.

## Güvenlik olayı

Uygulama şüpheli girişleri, yetki değişikliklerini, indirmeleri, tahsilat kayıtlarını ve reddedilen işlemleri değiştirilemeyen bir kayda yazar. Müdür bunları **Kurum Ayarları > Giriş güvenliği** sayfasında görür. Kayıtta şifre, kod, IP adresi, dosya adı veya not metni bulunmaz.

Uyarı koşulları: aynı hesapta 15 dakikada 5 başarısız deneme, 10 ayrı hesapta başarısız deneme, başarısız denemelerden sonra giriş, oturumun başka kurumun adresinde kullanılması ve zararlı dosya. Uyarı müdürlere uygulama içinde, kayıtlı telefonlarına ve kurumun e-posta hesabı kuruluysa e-postayla gider. Aynı uyarı aynı hesap için saatte en çok bir kez gönderilir.

Bir olayda sırayla:

1. **Sorumlu:** Kurumda müdür, sunucuda sistemi işleten kişi olayı üstlenir. Saati ve kimin fark ettiğini yazın.
2. **Durdurma:** Müdür hesabın oturumlarını kapatır, hesap sahibi şifresini yeniler. Öğrenci hesabı pasifleştirilebilir.
3. **Kapsam:** Olay listesinde o saatten sonraki "Veri ve tahsilat" ile "Yetki ve hesap" kayıtlarına bakın. Hangi kayıtların kime açıldığını ve kaç kişinin etkilendiğini yazın. Sunucu kaydındaki `request_id` satırları isteğin saatini ve sayfasını gösterir.
4. **Bildirim:** Kişisel veriler başkasının eline geçtiyse kurum, öğrendikten sonra en geç 72 saat içinde Kişisel Verileri Koruma Kuruluna bildirir ve etkilenen kişilere haber verir. Bu karar kurumun sorumlusuna aittir, uygulama kendiliğinden bildirim yapmaz.
5. **Kapanış:** Nedeni ve alınan önlemi yazın. Kayıtlar silinmediği için olay sonradan yeniden incelenebilir.

Kayıtlı olmayan e-posta adresleriyle yapılan denemeler hiçbir kuruma ait olmadığından bu listeye girmez, yalnız sunucunun istek kaydında 401 olarak görünür.

## İkinci API sunucusu

Oturumlar, iki adımlı doğrulama ve taksit hatırlatmaları zaten veritabanında tutulur. İkinci sunucudan önce üç şey ortak olmalı:

1. **Ayarlar:** İki sunucuda aynı `RELEASE`, `DATABASE_URL` ve aynı anahtarlar kullanılır. Anahtarlar farklıysa oturumlar, şifreli alanlar ve sayaçlar tutmaz.
2. **Sayaçlar:** `migrate` çalıştıktan sonra iki `runtime.env` dosyasına da `RATE_LIMIT_STORAGE=database` yazın.
3. **Dosyalar:** `private_uploads` iki sunucuda da aynı ağ klasörüne bağlanır ve uid 10001 yazabilir. Ortak değilse ödev dosyası ve logo yalnız yüklendiği sunucuda açılır.

Örnekte `10.0.0.11` Caddy'nin çalıştığı sunucunun, `10.0.0.12` ikinci sunucunun özel ağ adresidir. İkinci sunucuda yalnız `api` açılır:

```yaml
# compose.second.yaml
services:
  api:
    ports: ["10.0.0.12:8000:8000"]
    environment:
      FORWARDED_ALLOW_IPS: 10.0.0.11
```

Birinci sunucunun `runtime.env` dosyasına `API_UPSTREAM='api:8000 10.0.0.12:8000'` yazıp `web` servisini yenileyin.

- 8000 portunu güvenlik duvarında yalnız `10.0.0.11` adresine açın. İki sunucu arasındaki trafik şifreli değildir, özel ağ dışından geçirmeyin.
- `FORWARDED_ALLOW_IPS` tek adres kalmalı. Geniş bir aralık, başkasının istemci adresi uydurup sınırları aşmasına izin verir.
- Duran sunucunun adresini `API_UPSTREAM` değerinden çıkarın. Caddy onu kendiliğinden devre dışı bırakmaz.

## Güven sınırı

- API portu sunucuya açılmaz. Uvicorn `X-Forwarded-*` başlıklarına yalnız Caddy'nin sabit adresinden (`172.30.14.2`) gelince inanır. Bunu `*` veya bütün ağ yapmayın: başka biri istemci adresini ve HTTPS bilgisini uydurabilir.
- Caddy istemcinin gönderdiği `X-Forwarded-*` değerlerini atar. Önüne CDN veya yük dengeleyici koyarsanız bu ayar yeniden tasarlanmalı.
- Caddy başka sitelere izin veren `Access-Control-*` başlıklarını kaldırır. Farklı adresten çalışan bir web istemcisi bu kurulumla API yanıtlarını okuyamaz.
- Adres korunur, çünkü API kurumu alan adından da bulur. Alan adının ilk parçası (`panel.example.com` için `panel`) başka bir kurumun koduyla aynı olmamalı.
- HTTPS zorunluluğu alt alan adlarını da kapsar ve tarayıcıda bir yıl kalır. HTTPS sunmayan alt alan adınız varsa önce onu düzeltin.
- Sırlar ortam değişkenidir, `docker inspect` çalıştırabilen herkes görür. Docker erişimini sınırlayın.

## Doğrulama

Yeni pencerede önce kabuk hazırlığını çalıştırın ve `$env:RELEASE` değerini çalışan sürüme ayarlayın. Her yanıtı tabloyla karşılaştırın.

```powershell
$site = 'https://ALAN_ADI'
curl.exe -sSI "http://ALAN_ADI/"
curl.exe -sSI -H 'Accept: text/html' "$site/"
curl.exe -sSi "$site/"
curl.exe -sSI "$site/assets/olmayan.js"
curl.exe -sSi "$site/olmayan"
curl.exe -sSi "$site/health"
curl.exe -sSi "$site/ready"
curl.exe -sSi -H 'Origin: https://baska.example' "$site/openapi.json" -o NUL -D -
docker @run ps
docker @run exec api id
docker inspect --format '{{index .Config.Labels "org.opencontainers.image.revision"}}' dershane-api-1
git rev-parse HEAD
```

Linux'ta `curl.exe` yerine `curl`, `NUL` yerine `/dev/null` yazın.

| İstek | Beklenen |
|---|---|
| `http://` | HTTPS adresine yönlendirme |
| `/`, Accept `text/html` | 200, HTML, `Cache-Control: no-cache`, güvenlik başlıkları |
| `/`, Accept `*/*` veya JSON | 200, `{"status":"ok",...}` |
| `/login` | 200, HTML |
| `/assets/` altındaki gerçek dosya | 200, `immutable` |
| Olmayan `/assets/*.js` | 404, HTML değil |
| `/olmayan` | 404, JSON |
| `/api/v1/olmayan`, oturumsuz | 403, JSON. Uygulama önce kurumu arar. Oturumla 404 |
| `/health`, `/ready` | 200, JSON, `Cache-Control: no-store` |
| `/docs`, `/redoc`, `/openapi.json` | 200 |
| Başka `Origin` | `Access-Control-*` başlığı yok |
| `api` satırı ve `id` | `healthy`, sunucuya açık port yok, uid 10001 |
| Son iki satır | Aynı Git kaydı. Farklıysa çalışan uygulama bu sürüm değildir |

Tarayıcıda giriş yapın. `dershane_refresh` çerezi Secure, HttpOnly ve SameSite=Strict olmalı. Hem `/auth/login` hem `/api/v1/auth/login` için bakın. Bir PDF yükleyin, `docker @run up -d --no-build --pull never --force-recreate api` sonrasında yeniden indirin. Başka bir bilgisayardan 8000 portunun kapalı olduğunu denetleyin.

## Doğrulanmayanlar

Denenenler: 89 sabit Python paketinin tümü `uv` ile manylinux_2_36 x86_64, Python 3.14.7 ve yalnız hazır paket koşuluyla çözüldü. Compose config, Hadolint, `caddy validate` ve Windows'ta yerel Caddy HTTPS denendi.

30–31.12.2026 denetimi, Windows'ta Docker olmadan, izole yerel PostgreSQL 17 kümeleri ve sentetik veriyle:

- **Kurtarma:** `pg_dump -Fc` ve `pg_restore --single-transaction`, 27 tablonun satır sayıları, rol ve RLS denetimi, üç veri anahtarının doğru ve yanlış değerleri, alıcı bilgilerinin temizliği, iki PDF ve logonun SHA karşılaştırması, çapraz kurum erişiminde 404, Caddy üzerinden veritabanı kesintisi ve dönüşü geçti.
- **CA doğrulaması:** 31.12.2026 tarihinde, ayrı geçici kümede, yerel CA ile uygulama rolü ve Alembic `ssl=verify-full` kullanarak bağlandı. Uygulama bağlantısı TLSv1.3 idi. Yanlış CA ve yanlış sunucu adı reddedildi.
- **E-posta:** Yönetici deneme iletisi yalnız yerel TLS alıcısında görüldü. Bu, dış teslim kanıtı değildir.

31.12.2026 – 02.01.2027 denetimi, geçici Alpine Linux sanal makinesinde Docker Engine 29.5.2, Compose 2.40.3, PostgreSQL 17.12 ve sentetik veriyle:

- **Konteyner:** İki imaj derlendi, `migrate` çalıştı, `api` sağlıklı ve uid 10001, port dışarı kapalı. Caddy yerel HTTPS, `/health`, `/ready`, veritabanı kesintisi ve dönüşü geçti. PDF, `api` yeniden oluşturulunca korundu. Yedek, ayrı veritabanına ve ayrı birime geri yüklendi.
- **Dış teslim:** Aynı Gmail hesabına iki ileti ulaştı. Android emülatörüne push, yerel uygulama sürecinden ulaştı. İkisi de bağımsız alıcı veya konteyner kanıtı değildir.

02.01.2027: `btree_gist` bulunmayan bir PostgreSQL 17 kümesinde geçiş, tablo oluşturmadan açıklamalı hatayla durdu.

02.01.2027: Aynı bilgisayarda iki ayrı API süreci, ayrı sayaç klasörleri, ortak veritabanı ve ortak dosya klasörüyle denendi. Giriş sınırı iki süreçte birlikte uygulandı, hatırlatma bir kez üretildi, birine yüklenen PDF diğerinden açıldı.

Aynı gün, `clamd` iletişim kuralını gerçek TCP bağlantısında konuşan yerel bir deneme sunucusuyla temiz, zararlı, yanıtsız ve hatalı tarama sonuçları denendi.

Henüz denenmeyenler:

- Gerçek ClamAV motoru ve imza güncellemesi.
- İki ayrı sunucu, ağ klasörü ve Caddy'nin birden çok `API_UPSTREAM` adresiyle çalışması.
- Bu dosyadaki ve `recovery.md` içindeki PowerShell bloklarının birebir çalışması, CA dosyasının konteynere bağlanması.
- Gerçek alan adıyla sertifika alma ve yenileme, HTTP/3 ve gerçek istemci adresinin sayaçlara ulaşması.
- Önceki gerçek sürüme geri dönüş.
- `backup.py` ve `monitor.py` betiklerinin Linux sunucuda zamanlayıcıyla çalışması, yedeğin gerçek ikinci konuma yazılması ve uyarının gerçek bir kanala ulaşması.
- Firebase dosyasının konteynere bağlanması ve konteynerden gönderim, fiziksel telefonda push, bağımsız bir posta kutusunda SPF ve DKIM sonucu.

Bilinen sınırlar:

- Push bildirimi varsayılan kurulumda kapalıdır. Hizmet hesabı dosyası imaja girmez, yalnız yukarıdaki ek dosyayla bağlanır.
- Paketler sürümle sabittir, Python paketlerinde ayrıca özet denetimi yoktur.
