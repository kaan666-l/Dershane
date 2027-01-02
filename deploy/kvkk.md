# Kişisel veriler: envanter, yurt dışına aktarım ve VERBİS

Bu belge ürünün ne yaptığını ve kurumun neye karar vereceğini anlatır. Hukuki görüş değildir. Kararları kurum, hukukçusuyla birlikte verir ve **Kurum ayarları → Veri envanteri** bölümüne yazar.

## Kim neden sorumlu

| | Sorumlu |
|---|---|
| Hangi verinin neden tutulduğu, hukuki dayanak, saklama süresi, aydınlatma metni, başvurulara yanıt | Kurum (veri sorumlusu) |
| Sunucuyu işletmek, yedek almak, güncellemek | Kurum adına işleten kişi veya şirket (veri işleyen). Aralarında yazılı sözleşme gerekir |
| Yazılımın erişimi kurumla ve görevle sınırlaması, kayıtların şifrelenmesi, izlerin silinememesi | Ürün |

## Tutulan veriler

Liste [data_inventory.py](../backend/app/core/data_inventory.py) dosyasındadır ve ayarlar sayfasında aynısı görünür. Veritabanına yeni bir tablo eklenir de listeye yazılmazsa testler geçmez.

- Özel nitelikli veri (sağlık, din, biyometri) için alan yoktur. Yoklama notu, izin gerekçesi, öğretmen notu ve acil durum bilgisi gibi serbest metinlere de yazılmamalıdır. Personelinizi bu konuda uyarın.
- T.C. kimlik numarası zorunlu değildir. Gerekmiyorsa girmeyin.
- Kart bilgisi alınmaz.

## Aydınlatma ve açık rıza ayrı tutulur

Kurul'un 18.02.2026 tarihli ve 2026/347 sayılı ilke kararına göre aydınlatma metni için onay veya rıza istenmez, yalnız okunduğuna dair geri bildirim alınabilir. Açık rıza ayrı başlıkta, ayrı beyanla istenir.

- **Aydınlatma:** Kişi metni Profilim sayfasında okur ve "Okudum, bilgi edindim" der. Hangi sürümü ne zaman okuduğu silinemeyen geçmişe yazılır. Metin değişince herkese yeniden gösterilir.
- **Açık rıza:** Kurum her konu için ayrı metin yayımlar. Öğrenci kendisi, yetkili veli her çocuğu için ayrı yanıt verir. Yanıt her zaman değiştirilebilir, izin verilmemesi hiçbir hizmeti kapatmaz.
- Ders, yoklama, ödev ve taksit için açık rıza istenmez. Bunların dayanağı eğitim sözleşmesidir.
- Hazır gelen aydınlatma metni taslaktır. Kurul, başkasının metnini olduğu gibi kullanmayı hukuka aykırı sayıyor. Kendi unvanınıza ve faaliyetinize göre düzenleyin.

## Yurt dışına aktarım

Kanun'un 9. maddesi 01.06.2024'te değişti. Sürekli bir aktarım için yeterlilik kararı veya uygun güvence gerekir. Uygulamada en kolayı standart sözleşmedir: imzadan sonra **beş iş günü** içinde Kurul'a bildirilir. Kişinin açık rızası yalnız arızi, yani düzenli olmayan aktarımda dayanak olur. Her gün giden bildirim ve e-posta arızi değildir.

| Hizmet | Ne gider | Nereye | Ne zaman |
|---|---|---|---|
| Mobil bildirim (Firebase, Google) | Cihaz adresi, bildirimin başlığı ve metni. Metinde öğrencinin adı geçebilir | Yurt dışı | Yalnız sunucuya Firebase hizmet dosyası konursa ve kişi cihazında bildirime izin verirse |
| E-posta | Alıcının adresi, iletinin metni | Seçilen hizmete bağlı. Gmail ve Microsoft 365 yurt dışıdır | Parola yenileme, doğrulama, eksik ödev, güvenlik uyarısı |
| Sunucu ve yedekler | Bütün kayıtlar | Kiralanan yere bağlı | Her zaman |

Sayfalar yazı tipi, ölçüm veya reklam için başka bir siteye istek göndermez.

**Öneri:** Standart sözleşme hazır değilse Firebase dosyasını koymayın. Uygulama içi bildirimler onsuz da çalışır. Sunucuyu, yedeği ve e-posta hizmetini Türkiye'de tutmak bu işlemi gereksiz kılar.

## VERBİS

Kurul'un 2018/87 sayılı kararına göre (2025/1572 ve 2025/2393 ile değişik) şu ikisi birlikte sağlanıyorsa kayıt zorunluluğu yoktur:

1. Yıllık çalışan sayısı 50'den az ve yıllık mali bilanço toplamı 100 milyon liradan az. Bilanço usulüne göre defter tutmayanlarda yalnız çalışan sayısına bakılır.
2. Asıl faaliyet özel nitelikli veri işlemek değil. Dershanede asıl faaliyet eğitimdir.

Muafiyet yalnız kaydı kaldırır. Aydınlatma, güvenlik, saklama süresi ve başvuru yükümlülükleri sürer. Sınırlar değişebilir, her yıl yeniden bakın.

## Saklama süresi

Kurum belirler. Bilinen iki sınır: ticari defter ve belgeler 10 yıl (Türk Ticaret Kanunu m. 82), vergi belgeleri 5 yıl (Vergi Usul Kanunu m. 253). Yedeklerde silinen kayıt en çok 35 gün daha kalır, bakınız [recovery.md](recovery.md).

## Kaynaklar (02.01.2027'de okundu)

- [2026/347 sayılı ilke kararı: aydınlatma ve açık rıza ayrı düzenlenir](https://www.kvkk.gov.tr/Icerik/8710/veri-sorumlulari-tarafindan-acik-riza-ve-aydinlatma-metinlerinin-ayri-ayri-duzenlenmesi-gerektigi-hakkinda-kisisel-verileri-koruma-kurulunun-18-02-2026-tarihli-ve-2026-347-sayili-ilke-kararina-iliskin-kamuoyu-duyurusu)
- [Yurt dışına aktarım](https://www.kvkk.gov.tr/Icerik/2053/Yurtdisina-Aktarim)
- [VERBİS muafiyeti: 2025/1572 ve 2025/2393 sayılı kararlar](https://www.kvkk.gov.tr/Icerik/8577/kisisel-verileri-koruma-kurulunun-04-09-2025-tarihli-ve-2025-1572-sayili-kararinin-uygulama-esaslarina-iliskin-kamuoyu-duyurusu)
- [Aydınlatma tebliği](https://www.kvkk.gov.tr/Icerik/4132/aydinlatma-yukumlulugunun-yerine-getirilmesinde-uyulacak-usul-ve-esaslar-hakkinda-teblig)
