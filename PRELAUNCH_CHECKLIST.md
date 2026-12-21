# Dershane SaaS canlıya geçiş kontrol listesi

## Canlıya çıkıştan önce

- [ ] PostgreSQL uygulama rolünü tablo sahibi ve migration rolünden ayır. Uygulama rolü NOSUPERUSER ve NOBYPASSRLS olmalı. Gerekli tablo ve dizilere en az yetkiyi ver. Yerelde iki ayrıcalık da açık.
- [ ] Girişte kurumun güvenilir kaynaktan çözülmesini ve kayıt sırasında yeni kurum bağlamının kurulmasını doğrula. E-posta ile kurumlar arası ilk arama şu anda kullanıcı tablosunu okumayı gerektiriyor. Kurum kodu tek başına yetki kanıtı değildir.
- [ ] Test ortamında users ve student_profiles için mevcut RLS taslağını sürümlü ve geri alınabilir bir Alembic migration'ına dönüştür. Eksik veya boş bağlamda erişimi reddet. Okuma ve yazmada tenant_id eşleşmesini USING ve WITH CHECK ile uygula. ENABLE ve FORCE durumunu kontrol et. Yerelde bu iki tabloda RLS kapalı.
- [ ] study_sessions ve study_session_students üzerindeki etkin ve zorunlu RLS politikalarını ayrıcalıksız çalışma rolüyle tekrar sına. Diğer kurum tablolarını da envantere al. ORM filtresi ham SQL, bağımsız oturum ve ayrıcalıklı bağlantı için yeterli güvence sağlamaz.
- [ ] İki kurumla giriş, kayıt, rol değişimi, veli bağı, birebir ve grup yoklaması, öğretmen yetkisi ve ardışık işlemlerde bağlantı havuzu izolasyonunu test et. Test tabloları canlı RLS doğrulamasının yerini tutmaz.
- [ ] Yedekten geri yüklemeyi dene. Alembic current ile heads aynı sürümü göstermeli. Grup kayıtları varken eski birebir şemaya veri kayıpsız dönüş planını ayrıca doğrula.

## Yerel şema ve takvim doğrulaması

- [x] PostgreSQL ile Alembic sürümü `fb98e4a2173c` üzerinde eşleşti. Yoklama ve notlar birebir etütlerde `study_sessions`, gruplarda `study_session_students` üzerinden okunuyor. Devamsızlık özeti aynı kayıtları kullanıyor.
- [x] `teacher_availabilities`, `teacher_leaves` ve `tenant_holidays` alanları mevcut. Yeni tablo veya migration gerekmedi.
- [ ] Yerel bağlantıda `rolsuper` ve `rolbypassrls` açık. `users`, `student_profiles`, takvim ve bildirim tablolarında RLS kapalı. Canlıya çıkmadan önce ayrıcalıksız kullanıcı ile her kurum için hem izin verilen hem reddedilen istekleri doğrula. Geçici test tabloları RLS politikalarını kopyalamaz.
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
