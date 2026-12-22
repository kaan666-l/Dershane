# Dershane SaaS canlıya geçiş kontrol listesi

## Yerel izolasyon doğrulaması

- [x] Uygulama `DATABASE_URL` ile `dershane_app` rolünde çalışıyor. Yönetici hesabı değişmedi. Rol tablo sahibi değil. Superuser, BYPASSRLS, şema oluşturma, rol ve veritabanı yönetimi yetkileri kapalı.
- [x] `d621c30f842a` ile `users`, `student_profiles`, `tenants` ve diğer kurum tablolarında RLS zorunlu. İki mevcut etüt politikası korundu. Yönetim tablosu `alembic_version` uygulamaya kapalı.
- [x] Girişte iki dar kapsamlı fonksiyon yalnızca kurum kimliği döndürüyor. Sahipleri `dershane_lookup` oturum açamaz, parola sütununu okuyamaz. Kayıt ilk INSERT öncesi kurum kimliğini oluşturur. Yetkili isteklerde imzalı token, aktif kullanıcı ve kurum eşleşmesi doğrulanır.
- [x] 18 tabloda iki kurum ve boş bağlamla ham SQL testleri geçti. Dört hesaplı API testi gerçek tablolarda, dış işlemi geri alarak çalışıyor. Tek havuz bağlantısında commit ve rollback sonrası bağlam sıfırlanıyor.
- [x] Yöneticiyle upgrade, downgrade ve tekrar upgrade doğrulandı. Downgrade eski RLS durumuna döner ve çalışma rolünden uygulama tablolarının izinlerini geri alır. Eski uygulama sürümüne dönüşte bağlantıyı ayrıca planla.

## Canlı öncesi beş kontrol

- [x] Sözleşme ve manuel tahsilat yalnız müdüre açık. Ayrı finans rolü yok. Rehberlik risklerini müdür, rehberlikçi ve öğrenci koçu okuyabilir. Eksik risk tablosu `db45ec01a78f` ile eklendi ve RLS zorunlu.
- [x] Müdür ekranı taksitleri PostgreSQL’den okuyor. Manuel tahsilat sonrası yeniden sorguluyor. Aynı taksit için ikinci kayıt reddediliyor.
- [x] Öğrenci pasifleştirme yalnız müdüre açık. Geçmiş kayıtlar korunuyor. Pasif öğrenci giriş yapamıyor ve mevcut oturumu reddediliyor.
- [x] IP başına dakika sınırı girişte 10, kayıtta 5. Her iki uç aynı 429 yanıtını veriyor.
- [x] İstemci API adresi `VITE_API_BASE_URL` üzerinden tek noktada belirleniyor. Üretimde boşsa aynı origin kullanılıyor.
- [x] Aynı sunucuda aynı hizmet hesabıyla çalışan worker’lar ortak SlowAPI sayaçlarını kullanır. DERSHANE_LIMIT_DIR yalnız bu hizmetin yazabildiği yerel bir dizin olmalı. Test dizini ayrıdır.
- [ ] Birden fazla sunucuya geçmeden önce dağıtık limit deposu kur. SQLite dosyasını ağda paylaşma. Proxy başlıklarını yalnız güvenilir proxy adreslerinden kabul et.
- [ ] Çevrim içi ödeme ve webhook 503 döndürüyor. Sağlayıcı imzası, kurum eşlemesi ve tekrarlanan bildirimleri güvenli işleme doğrulanana kadar kapalı tut.

## Staging ve üretim

- [ ] Her ortamda ayrı bir PostgreSQL kümesi veya ayrı rol adları kullan. Önce Alembic ile `fb98e4a2173c` sürümüne gel. Hedef veritabanında yöneticiyle `psql -X -f migrations/setup_runtime.sql` çalıştır. Betik rol zaten varsa durur ve yeni parola için etkileşimli istem kullanır. Yönetici fonksiyon sahipliğini devredebilmelidir.
- [ ] Uygulamaya yalnız `DATABASE_URL` ver. `MIGRATION_DATABASE_URL` değerini yalnız dağıtım işine sağla. Alembic bu değer yoksa çalışma adresine döner. Proje kökünden `python -m alembic upgrade head` çalıştır. Eski `0001_row_level_security.sql` taslağını ayrıca uygulama.
- [ ] PUBLIC kaynaklı CONNECT ve TEMP izinlerini kontrol et. Yerelde PostgreSQL 17 için pg_hba.conf başında yalnız uygulama rolünün hedef dışındaki veritabanlarına bağlantısı reddediliyor. Üretimde sunucu erişim kurallarını ve ağ sınırlarını ayrıca doğrula. public şemasında PUBLIC için CREATE olmamalı.
- [ ] Yeni tabloları aynı migration sahibiyle oluştur. Varsayılan DML izinleri RLS oluşturmaz. Kurum tablolarına aynı işlemde ENABLE, FORCE, USING ve WITH CHECK ekle. Yönetim tablolarına uygulama erişimini kaldır. Kısıtlı rolle `python -m pytest -q` çalıştır.
- [ ] Kurum GUC değeri uygulamanın güven sınırıdır. İstemciye doğrudan SQL erişimi verme. Kimliği doğrulanmış kurum bağlamı bulunmayan harici işlemler için, özellikle ödeme sağlayıcısı geri çağrısında, imzalı kaynak ile kurum eşleşmesini devreye almadan işlem açma.
- [ ] Yedekten geri yüklemeyi dene. Alembic current ile heads aynı sürümü göstermeli. Grup kayıtları varken eski birebir şemaya veri kayıpsız dönüş planını ayrıca doğrula.

## Yerel şema ve takvim doğrulaması

- [x] PostgreSQL ile Alembic sürümü `db45ec01a78f` üzerinde eşleşti. Yoklama ve notlar birebir etütlerde `study_sessions`, gruplarda `study_session_students` üzerinden okunuyor. Devamsızlık özeti aynı kayıtları kullanıyor.
- [x] `teacher_availabilities`, `teacher_leaves` ve `tenant_holidays` alanları mevcut. Yeni tablo veya migration gerekmedi.
- [ ] Türkiye tatil takvimini her eğitim yılı başında resmî takvimle karşılaştır. Dini bayramlarda tahmini tarihler olabilir. Yarım gün kontrolü İstanbul saatiyle 13.00’te başlar.
- [ ] Haftalık kaydı olmayan öğretmenin saat kısıtı yoktur. İlk kayıtla birlikte yalnız tanımlı aralıklar kullanılabilir. Program içe aktarma eski aralıkları arşivler. Güncel takvimle çakışan geçmiş yoklamalar okunabilir, değiştirilemez.

## Kimlik bilgileri ve bildirimler

- [ ] Önceki hata çıktısında görünen SMTP parolasını sağlayıcıda iptal et ve yenile. Eski ortak varsayılanlarla açılan hesapları parola sıfırlamaya yönlendir. Hassas değerleri yalnızca gizli yapılandırma üzerinden sağla.
- [ ] Uygulama çalışma ortamında DATABASE_URL ve mevcut şifreleme ayarlarını doğrula. Geliştirme sunucusu yerine HTTPS, izinli CORS kaynakları ve ortam bazlı API adresleri yapılandır.
- [ ] Push kullanılacaksa Firebase hizmet hesabını depo dışında güvenli bir dosyadan sağla. Yetkili test cihazında gerçek teslimatı doğrula. SMTP teslimatını ayrı test alıcısıyla sına. Otomatik testler dışarıya ileti göndermez.
- [ ] Hata günlüklerinde parola, alıcı adresi, cihaz kimliği, bildirim içeriği ve bağlantı dizesi bulunmadığını doğrula. Git geçmişinde daha önce yayımlanmış gerçek bir sır tespit edilirse iptal et.

## Sürüm doğrulaması

- [ ] Desteklenen Node ve Python sürümlerinde temiz kurulumla pytest, npm run lint ve npm run build çalıştır. ESLint 9 desteği sonlandı. Eklenti uyumluluğunu doğrulayarak desteklenen ana sürüme geç.
- [ ] Lint, build ve testler geçtikten sonra main dalına dokunmadan ilgili dalların uzak commit kimliklerini kontrol et.
- [ ] Öğretmen ve müdürde kaydın notuyla döndüğünü, öğrenci ve velide sadece ilgili öğrencinin durumlarının göründüğünü sayfa yenilemesi ve hesap değişimi ile doğrula.
