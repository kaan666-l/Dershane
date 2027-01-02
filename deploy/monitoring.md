# İzleme ve uyarı

[monitor.py](monitor.py) dakikada bir çalışır, sorunu sorumlu kişiye iletir ve düzelince ayrıca haber verir. Uygulamadan bağımsızdır, yalnız Python 3.12 veya üstünü ister.

## Neyi izler

| Denetim | Uyarı koşulu |
|---|---|
| Site | `/health` iki kez üst üste yanıt vermiyor veya yanlış yanıt veriyor |
| Veritabanı | Site çalışırken `/ready` iki kez üst üste başarısız |
| Sertifika | Geçersiz, süresi dolmuş veya 14 günden az kalmış |
| Disk | Verilen klasörün diskinde boş yer %10'un altında veya disk okunamıyor |
| Yedek | Son yedek hata vermiş, son başarılı yedek 12 saatten eski veya yedek diski okunamıyor |
| Yedek dosyaları | Kaydı olan ama yükleme klasöründe bulunmayan dosya var |
| Hata oranı | Son 10 dakikada en az 5 istek ve isteklerin en az %5'i sunucu hatası vermiş, iki kez üst üste |

Aynı sorun sürerken dört saatte bir yinelenir. Hiçbir kanalın kabul etmediği ileti bir sonraki turda yeniden denenir. İletilerde kişisel veri, parola ve kanal adresi bulunmaz.

## Nerede çalışır

- **Sunucuda:** yedek, disk ve hata oranı yalnız burada görülür.
- **Başka bir makinede:** site, veritabanı ve sertifika denetimi. Sunucu tümüyle kapanırsa üzerindeki izleme de susar, bu yüzden ikinci bir göz gerekir. İkinci makine yoksa `heartbeat` kullanın: betik her turda bu adrese uğrar, dış hizmet ses kesilince uyarır.
- PostgreSQL başka sunucudaysa orada da yalnız `disks` ile çalıştırın.

## Ayar dosyası

`/etc/dershane/monitor.json`, sahibi `root`, izni `0600`. Kanal adresi ve parola içerdiği için daha geniş izinle çalışmaz. Kullanmadığınız satırı silin.

```json
{
  "name": "Dershane",
  "state": "/var/lib/dershane-izleme/durum.json",
  "site": "https://ALAN_ADI",
  "disks": ["/var/lib/docker", "/srv/dershane-yedek"],
  "backup": "/srv/dershane-yedek/status.json",
  "backup_hours": 12,
  "log_command": ["docker", "logs", "--since", "10m", "dershane-api-1"],
  "webhook": "https://UYARI_ADRESI",
  "mail": {"server": "POSTA_SUNUCUSU", "port": 587, "username": "KULLANICI", "password": "PAROLA", "from": "GONDEREN", "to": "SORUMLU"},
  "heartbeat": "https://NABIZ_ADRESI"
}
```

`webhook` adresine `text`, `check` ve `state` (`problem`, `resolved`, `test`) alanlı JSON gönderilir. İki kanal da tanımlıysa ikisi de denenir. Posta için kurumun değil, sistemi işletenin hesabını kullanın ve alıcının bu siteye bağlı olmayan bir adresi olsun.

`/etc/systemd/system/dershane-izleme.service`:

```ini
[Unit]
Description=Dershane izleme
After=network-online.target

[Service]
Type=oneshot
TimeoutStartSec=5min
StateDirectory=dershane-izleme
ExecStart=/usr/bin/python3 /opt/dershane-yedek/monitor.py /etc/dershane/monitor.json
```

`/etc/systemd/system/dershane-izleme.timer`:

```ini
[Timer]
OnCalendar=minutely
AccuracySec=5s

[Install]
WantedBy=timers.target
```

```bash
install -m 0644 deploy/monitor.py /opt/dershane-yedek/monitor.py
python3 /opt/dershane-yedek/monitor.py /etc/dershane/monitor.json --test
systemctl daemon-reload && systemctl enable --now dershane-izleme.timer
```

## Kabul denemesi

Canlıya almadan önce, sorumlu kişi telefonu elindeyken:

1. `--test` iletisi alıcıya ulaşmalı. Betiğin "kabul etti" demesi yetmez, iletiyi gözünüzle görün.
2. `api` servisini durdurun. İki dakika içinde "SORUN", başlatınca "DÜZELDİ" iletisi gelmeli.
3. Yedeği yanlış veritabanı adıyla bir kez çalıştırın. "Yedek alınamadı" iletisi, doğru yedekten sonra "DÜZELDİ" iletisi gelmeli.

## Uyarı gelince

| İleti | İlk bakılacak yer |
|---|---|
| Siteye ulaşılamıyor | Sunucu açık mı, `docker ps`, alan adı yönlendirmesi |
| Uygulama çalışmıyor | `docker logs --since 10m dershane-api-1` |
| Veritabanına ulaşamıyor | PostgreSQL servisi, ağ, veritabanı sunucusunun diski |
| Sertifika | `web` servisinin kaydı, 80 ve 443 portları |
| Boş yer kaldı | Eski imajlar, günlükler, yedek saklama süresi. Yüklenen dosyaları elle silmeyin |
| Yedek alınamadı | `journalctl -u dershane-yedek.service`, [recovery.md](recovery.md) |
| İstekler hata verdi | İstek kaydındaki `error` ve `route` alanları. Aynı adres yineleniyorsa son güncellemeyi geri alın |

Yetkisiz erişim şüphesi varsa [README.md](README.md) içindeki "Güvenlik olayı" bölümünü izleyin.

## Denenenler

02.01.2027, Windows, gerçek uygulama, ayrı bir yerel PostgreSQL kümesi, sentetik veri ve yerel bir uyarı alıcısı: veritabanı kesintisi, uygulama kesintisi ve başarısız yedek uyarıldı, üçünün düzelmesi de bildirildi. **Gerçek bir uyarı kanalına teslim, systemd zamanlayıcısı ve `docker logs` ile okuma henüz denenmedi.**
