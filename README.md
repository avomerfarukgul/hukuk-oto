# Onaylı Hukuk Paylaşımı

Bot metin veya video üretmez. Yalnız avukatın onayladığı `icerik/YYYY-AA-GG.json` ve `icerik/YYYY-AA-GG.mp4` dosyalarını Instagram ve Facebook'ta yayınlar. Video yerine `gorseller` alanı varsa 1-10 JPEG görseli fotoğraflı (kaydırmalı) gönderi olarak yayınlar: `[{"dosya": "icerik/YYYY-AA-GG-kart1.jpg", "sha256": "..."}]`. İçerikte `makale` alanı varsa aynı karara dayanan makaleyi, `icerik/YYYY-AA-GG-kapak.png` kapağıyla gulavukatlik.com'a ekler.

Yayın yapılmayan durumlar: dosya veya video özeti (SHA-256) tutmuyor, tarih bugün değil, bugün paylaşım yapılmış, başlık daha önce kullanılmış, açıklamada link/etiket/hesap adı var, bilgilendirme notu yok, makalede link veya kararın künyesi eksik. Makale gönderimi yinelenmez; hata olursa önce siteye bakılır.

`dry_run` yalnız doğrular, hiçbir yere göndermez.
