# Günlük Gündem + Yargıtay Kararı Otomasyonu (%100 Ücretsiz)

Bu proje; **n8n Cloud**, **HCTI** ve **JSON2Video** olmadan aynı Instagram Reels + Telegram + `gulavukatlik.com` otomasyonunu **GitHub Actions + Playwright + FFmpeg + Cloudinary (Ücretsiz Plan)** üzerinde **0 TL** maliyetle çalıştırır.

## Ne Yapar?
- Her gün **10:00 (Türkiye saati)** otomatik çalışır (`cron: 0 7 * * *` UTC).
- Google News Türkiye gündeminden ilk 15 başlığı çeker.
- `data/published_topics.json` dosyasından son 14 paylaşılan konuyu okuyup Gemini'nin aynı konuyu tekrar seçmesini engeller.
- Playwright Chromium ile 1080×1350 lacivert-altın Yargıtay kartını üretir (HCTI yerine).
- FFmpeg ile kartı ve `assets/ofg-hukuk-fon.mp3` sesini birleştirip 1080×1920 12 saniyelik Reels videosu üretir (JSON2Video yerine).
- Görseli ve videoyu ücretsiz **Cloudinary** hesabına yükler.
- Telegram'a önizleme, Instagram'a Reels (durum kontrollü) ve `gulavukatlik.com` sitesine SEO makalesi yayınlar.
- Herhangi bir adımda hata çıkarsa Telegram'a otomatik hata bildirimi gönderir.

## 5 Dakikada Kurulum

### 1. Ücretsiz Cloudinary Hesabı Aç (Kredi Kartsız)
1. https://cloudinary.com adresinden ücretsiz hesap aç.
2. Dashboard ekranındaki 3 bilgiyi kopyala:
   - `Cloud Name`
   - `API Key`
   - `API Secret`

### 2. GitHub'da **Private (Gizli)** Repo Oluştur
1. GitHub'da yeni bir **Private** repo oluştur (ör. `hukuk-otomasyon-bot`).
2. Bu klasördeki tüm dosyaları o repoya yükle (`git push`).

### 3. GitHub Secrets Ekle
Repoda **Settings → Secrets and variables → Actions → New repository secret** yolundan şu 9 gizli anahtarı ekle:

| Secret Adı | Nereden Alınır |
|---|---|
| `GEMINI_API_KEY` | Google AI Studio / mevcut Gemini anahtarın |
| `CLOUDINARY_CLOUD_NAME` | Cloudinary Dashboard |
| `CLOUDINARY_API_KEY` | Cloudinary Dashboard |
| `CLOUDINARY_API_SECRET` | Cloudinary Dashboard |
| `TELEGRAM_BOT_TOKEN` | BotFather / mevcut Telegram bot token'ın |
| `TELEGRAM_CHAT_ID` | Telegram sohbet ID'n (`1571867956`) |
| `INSTAGRAM_USER_ID` | Instagram Business hesap ID'n (`17841432549632196`) |
| `INSTAGRAM_ACCESS_TOKEN` | Meta Graph API uzun ömürlü erişim token'ın |
| `BLOG_API_KEY` | `gulavukatlik.com` makale API anahtarın |

### 4. İlk Test (Yayın Yapmadan)
1. Repoda **Actions** sekmesine gir → **Günlük Gündem + Yargıtay Instagram & Blog Botu** → **Run workflow**.
2. **Sadece test üretimi yap (`dry_run`)** kutusunu işaretle ve çalıştır.
3. Tamamlandığında **Artifacts → `dry-run-media`** içinden üretilen PNG görseli ve MP4 Reels videosunu indirip kontrol edebilirsin.

### 5. Eski n8n Botunu Kapat
GitHub Actions sorunsuz çalıştıktan sonra çift paylaşım olmaması için n8n Cloud üzerindeki workflow'u pasife (`Inactive`) almayı unutma.
