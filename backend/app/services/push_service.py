# 🚀 Firebase Admin SDK başlatma ve Push Notification servisi

import logging
import os
from typing import List
import firebase_admin
from firebase_admin import credentials, messaging
from dotenv import load_dotenv

# 🚀 Uygulama çalışmadan hemen önce .env dosyasındaki ortam değişkenlerini yüklüyoruz
load_dotenv()

logger = logging.getLogger(__name__)

# .env'den dosya yolunu çekiyoruz, yoksa varsayılanı kullanıyoruz
CRED_FILENAME = os.getenv("FIREBASE_CREDENTIALS_PATH", "firebase_credentials.json")

# 🚀 Firebase Admin SDK'yı başlatıyoruz
if not firebase_admin._apps:
    try:
        current_dir = os.getcwd()
        cred_path = os.path.join(current_dir, CRED_FILENAME)
        print(f"\n🔍 [DEBUG] Aranan JSON Yolu: {cred_path}")
        
        if os.path.exists(cred_path):
            cred = credentials.Certificate(cred_path)
            firebase_admin.initialize_app(cred)
            print("🔥 Firebase Admin SDK başarıyla başlatıldı.")
            logger.info("🔥 Firebase Admin SDK başarıyla başlatıldı.")
        else:
            print(f"❌ [HATA] '{cred_path}' dosyası BULUNAMADI! Lütfen dosya konumunu kontrol et.")
            logger.error(f"❌ [HATA] '{cred_path}' dosyası bulunamadı!")
    except Exception as e:
        print(f"❌ [KRİTİK HATA] Firebase başlatılamadı: {e}")
        logger.warning(f"⚠️ Firebase başlatılamadı, sistem Mock modunda çalışacak: {e}")

async def send_push_notification(tokens: List[str], title: str, body: str, data: dict = None) -> None:
    # Verilen FCM token listesine sahip cihazlara gerçek anlık push bildirim ve deep linking verisi fırlatır.
    
    if not tokens:
        return

    # Değerlerin tamamının string olduğundan emin olalım (Firebase zorunluluğu)
    formatted_data = {str(k): str(v) for k, v in (data or {}).items()}

    # Eğer firebase başlatılamadıysa güvenli çıkış (Mock)
    if not firebase_admin._apps:
        print(f"\n📱 [PUSH MOCK] -> Alıcı Token Sayısı: {len(tokens)} | Başlık: {title} | Mesaj: {body} | Data: {formatted_data}\n")
        logger.info(f"📱 [PUSH MOCK] Başlık: {title} | Tokenlar: {tokens} | Data: {formatted_data}")
        return

    try:
        message = messaging.MulticastMessage(
            notification=messaging.Notification(
                title=title,
                body=body,
            ),
            data=formatted_data if formatted_data else None,  # 🚀 Deep linking verileri
            tokens=tokens,
        )
        response = messaging.send_each_for_multicast(message)
        logger.info(f"📱 [PUSH BAŞARILI] Gönderilen: {response.success_count}, Başarısız: {response.failure_count}")
        print(f"\n✅ [PUSH BAŞARILI] -> {response.success_count} cihaza gerçek FCM push bildirimi fırlatıldı!\n")
    except Exception as e:
        logger.error(f"❌ [HATA] Push bildirim gönderilemedi: {str(e)}")
        print(f"\n❌ [PUSH HATA] -> {str(e)}\n")