# Günlük Hukuk Paylaşımı (onaylı içerik)

Otomatik zamanlama ve yapay zekâya metin yazdırma KALDIRILDI (24.12.2026). Bot yalnız avukatın onayladığı metni paylaşır.

1. İçerik `icerik/YYYY-AA-GG.json` olarak eklenir (alanlar: `test/ornek-icerik.json`).
2. `daily-post.yml` elle, dosya yolu ve SHA-256 özetiyle başlatılır.
3. Dosya eksikse, özeti tutmuyorsa, tarihi bugün değilse veya başlık daha önce paylaşıldıysa yayın yapılmaz.

Hedefler: Instagram Reels, Facebook Reels, gulavukatlik.com, Telegram (önizleme ve X taslağı). Gemini yalnız seslendirme ve arka plan görseli için kullanılır.
Yayınsız deneme: `dry_run` işaretlenir.
