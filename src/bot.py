from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests


ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_FILE = ROOT_DIR / "data" / "published_topics.json"


def env_required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"Eksik ortam değişkeni / GitHub Secret: {name}")
    return value


def http_request_with_retry(
    method: str,
    url: str,
    retries: int = 3,
    delay: int = 5,
    timeout: int = 30,
    **kwargs,
) -> requests.Response:
    last_error = None
    for attempt in range(1, retries + 1):
        try:
            resp = requests.request(method, url, timeout=timeout, **kwargs)
            if resp.status_code >= 400:
                raise requests.HTTPError(f"HTTP {resp.status_code}: {resp.text[:500]}", response=resp)
            return resp
        except Exception as exc:
            last_error = exc
            if attempt < retries:
                print(f"[Retry {attempt}/{retries}] {method} {url} başarısız: {exc}. {delay}s bekleniyor...")
                time.sleep(delay)
    raise RuntimeError(f"{method} {url} {retries} deneme sonunda başarısız oldu: {last_error}")


def load_published_topics() -> list[dict]:
    if not DATA_FILE.exists():
        return []
    with DATA_FILE.open("r", encoding="utf-8") as f:
        data = json.load(f)
    return data if isinstance(data, list) else []


def _parse_iso_datetime(raw_ts: str) -> datetime | None:
    cleaned = str(raw_ts or "").strip()
    if not cleaned:
        return None
    cleaned = cleaned.replace("Z", "+00:00")
    cleaned = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", cleaned)
    try:
        dt = datetime.fromisoformat(cleaned)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return None


def already_published_today(published: list[dict]) -> bool:
    """Bugün (Türkiye saati UTC+3) içinde arşivde zaten yayın kaydı var mı kontrol eder."""
    tr_tz = timezone(timedelta(hours=3))
    today_tr = datetime.now(tr_tz).date()
    for row in published:
        dt = _parse_iso_datetime(row.get("date", ""))
        if dt and dt.astimezone(tr_tz).date() == today_tr:
            return True
    return False


def already_published_on_instagram_today() -> tuple[bool, str]:
    """Instagram hesabında bugün (TR UTC+3) zaten bot paylaşımı yapılmış mı canlı API'den kontrol eder."""
    ig_user_id = os.getenv("INSTAGRAM_USER_ID", "").strip()
    access_token = os.getenv("INSTAGRAM_ACCESS_TOKEN", "").strip()
    if not ig_user_id or not access_token:
        return False, ""

    tr_tz = timezone(timedelta(hours=3))
    today_tr = datetime.now(tr_tz).date()
    try:
        resp = http_request_with_retry(
            "GET",
            f"https://graph.facebook.com/v21.0/{ig_user_id}/media",
            retries=2,
            delay=3,
            params={
                "fields": "id,timestamp,caption,media_type",
                "limit": 5,
                "access_token": access_token,
            },
            timeout=20,
        )
        for item in resp.json().get("data", []):
            dt = _parse_iso_datetime(item.get("timestamp", ""))
            if not dt or dt.astimezone(tr_tz).date() != today_tr:
                continue
            caption_lower = _tr_lower(item.get("caption", ""))
            if any(marker in caption_lower for marker in ("bilgilendirme amaçlı", "hukuki mütalaa", "yargıtay")):
                return True, str(item.get("id", ""))
    except Exception as exc:
        print(f"[Uyarı] Canlı Instagram kontrolü yapılamadı (arşiv kontrolüyle devam ediliyor): {exc}")
    return False, ""


def save_published_topic(record: dict) -> None:
    DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
    topics = load_published_topics()
    topics.insert(0, record)
    with DATA_FILE.open("w", encoding="utf-8") as f:
        json.dump(topics[:100], f, ensure_ascii=False, indent=2)


def _tr_lower(text: str) -> str:
    return (
        str(text)
        .replace("İ", "i")
        .replace("I", "ı")
        .replace("Ğ", "ğ")
        .replace("Ü", "ü")
        .replace("Ş", "ş")
        .replace("Ö", "ö")
        .replace("Ç", "ç")
        .lower()
    )


REQUIRED_CONTENT_FIELDS = [
    "gundem_konusu",
    "kart_baslik",
    "daire_ve_karar_no",
    "kaynak_url",
    "instagram_caption",
]
VIDEO_FIELDS = ["video_dosyasi", "video_sha256"]
MAX_IMAGES = 10  # Instagram kaydırmalı gönderi sınırı
ALLOWED_CHANNELS = {"instagram", "facebook"}
BLOG_API_URL = "https://gulavukatlik.com/yonetim/api-makale-ekle.php"
ARTICLE_FIELDS = ["baslik", "ozet", "kategori", "html", "kapak_dosyasi", "kapak_sha256"]
ARTICLE_TAGS = {"h2", "h3", "p", "ul", "ol", "li", "strong", "em", "blockquote"}


def validate_article(article: dict, content: dict, published: list[dict], dry_run: bool) -> None:
    """Site makalesi: video ile aynı karara dayanır; link, etiket ve yönlendirme taşımaz (m.7/e)."""
    for field in ARTICLE_FIELDS:
        if not str(article.get(field) or "").strip():
            raise RuntimeError(f"Makalede eksik alan: {field}")
    body = article["html"]
    tags = re.findall(r"<\s*/?\s*([a-zA-Z0-9]+)([^>]*)>", body)
    if any(name not in ARTICLE_TAGS or attrs.strip() for name, attrs in tags) or body.count("<") != len(tags):
        raise RuntimeError("Makalede izin verilmeyen HTML etiketi var.")
    text = " ".join([article["baslik"], article["ozet"], re.sub(r"<[^>]+>", " ", body)])
    if re.search(r"https?://|www\.|\.com|#|@", text):
        raise RuntimeError("Makalede link, etiket veya hesap adı var (Reklam Yasağı Yön. m.7/e).")
    numbers = re.findall(r"\d{4}/\d+", content["daire_ve_karar_no"])
    if not numbers or any(no not in text for no in numbers):
        raise RuntimeError("Makalede videonun dayandığı kararın künyesi yok.")
    cover = (ROOT_DIR / article["kapak_dosyasi"]).resolve()
    if ROOT_DIR not in cover.parents or not cover.is_file():
        raise RuntimeError(f"Makale kapağı bulunamadı: {article['kapak_dosyasi']}")
    if hashlib.sha256(cover.read_bytes()).hexdigest() != article["kapak_sha256"].lower():
        raise RuntimeError("Makale kapağı onaylanan görselle aynı değil, yayın yapılmadı.")
    title = _tr_lower(article["baslik"]).strip(" ?.!")
    if not dry_run and any(_tr_lower(row.get("blogTitle") or "").strip(" ?.!") == title for row in published):
        raise RuntimeError(f"Bu makale başlığı daha önce kullanılmış: {article['baslik']}")


def approved_file(rel_path: str, sha256: str, label: str) -> Path:
    """Dosyanın depoda durduğunu ve avukatın onayladığı dosyayla aynı olduğunu doğrular."""
    path = (ROOT_DIR / rel_path).resolve()
    if ROOT_DIR not in path.parents or not path.is_file():
        raise RuntimeError(f"{label} bulunamadı: {rel_path}")
    if hashlib.sha256(path.read_bytes()).hexdigest() != sha256.lower():
        raise RuntimeError(f"{label} onaylanan dosyayla aynı değil, yayın yapılmadı: {rel_path}")
    return path


def validate_images(images: list[dict]) -> None:
    """Fotoğraflı gönderi: 1-10 onaylı JPEG (Instagram API yalnız JPEG kabul eder)."""
    if not isinstance(images, list) or not 1 <= len(images) <= MAX_IMAGES:
        raise RuntimeError(f"Görsel sayısı 1 ile {MAX_IMAGES} arasında olmalı.")
    for image in images:
        path = approved_file(str(image.get("dosya") or ""), str(image.get("sha256") or ""), "Görsel")
        if not path.read_bytes().startswith(b"\xff\xd8\xff"):
            raise RuntimeError(f"Görsel JPEG değil: {image['dosya']}")


def validate_music(music: dict, has_video: bool) -> None:
    """Instagram Audio API yalnız Reels'e müzik ekler; fotoğraf gönderisine eklenemez."""
    if not has_video:
        raise RuntimeError("Müzik yalnız Reels'e eklenebilir, içerikte video yok.")
    if not isinstance(music, dict) or not str(music.get("audio_id") or "").isdigit():
        raise RuntimeError("Müzikte geçerli audio_id yok.")
    for field in ("muzik_sesi", "video_sesi"):
        if field in music and not (isinstance(music[field], int) and 1 <= music[field] <= 100):
            raise RuntimeError(f"{field} 1-100 arasında tam sayı olmalı.")


def load_approved_content(published: list[dict], dry_run: bool) -> dict:
    """Avukatın onayladığı içerik dosyasını okur. Metin üretmez; dosya yoksa veya değişmişse yayın yapmaz."""
    print("1/8 Onaylı içerik okunuyor...")
    rel_path = env_required("ICERIK_DOSYASI")
    path = (ROOT_DIR / rel_path).resolve()
    if ROOT_DIR not in path.parents or not path.is_file():
        raise RuntimeError(f"Onaylı içerik dosyası bulunamadı: {rel_path}")
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != env_required("ICERIK_SHA256").lower():
        raise RuntimeError("İçerik dosyası onaylanan metinle aynı değil, yayın yapılmadı.")

    content = json.loads(raw.decode("utf-8"))
    for field in REQUIRED_CONTENT_FIELDS:
        if not str(content.get(field) or "").strip():
            raise RuntimeError(f"Onaylı içerikte eksik alan: {field}")
    channels = content.get("kanallar")
    if not channels or not set(channels) <= ALLOWED_CHANNELS or "instagram" not in channels:
        raise RuntimeError(f"Geçersiz kanallar: {channels}")

    # TBB Reklam Yasağı Yönetmeliği m.7/e: siteye yönlendirme ve öne çıkarma yok
    caption = content["instagram_caption"]
    if re.search(r"https?://|www\.|\.com|#|@", caption):
        raise RuntimeError("Açıklamada link, etiket veya hesap adı var (Reklam Yasağı Yön. m.7/e).")
    if "bilgilendirme amaçlı" not in _tr_lower(caption):
        raise RuntimeError("Açıklamada bilgilendirme notu yok.")

    # Yalnız görsel: iki kanalda fotoğraf gönderisi. Görsel + video: Instagram'da Reels, Facebook'ta fotoğraf.
    if "gorseller" in content:
        validate_images(content["gorseller"])
    if "gorseller" not in content or any(content.get(field) for field in VIDEO_FIELDS):
        for field in VIDEO_FIELDS:
            if not str(content.get(field) or "").strip():
                raise RuntimeError(f"Onaylı içerikte eksik alan: {field}")
        approved_file(content["video_dosyasi"], content["video_sha256"], "Video")
    if "muzik" in content:
        validate_music(content["muzik"], has_video=bool(content.get("video_dosyasi")))

    if content.get("makale"):
        validate_article(content["makale"], content, published, dry_run)

    if not dry_run:
        tr_today = datetime.now(timezone(timedelta(hours=3))).date().isoformat()
        if content.get("yayin_tarihi") != tr_today:
            raise RuntimeError(f"İçerik bugünün ({tr_today}) onaylı içeriği değil: {content.get('yayin_tarihi')}")
        new_title = _tr_lower(content["kart_baslik"]).strip(" ?.!")
        if any(_tr_lower(row.get("cardTitle", "")).strip(" ?.!") == new_title for row in published):
            raise RuntimeError(f"Bu başlık daha önce paylaşılmış: {content['kart_baslik']}")
    return content


def upload_to_cloudinary(file_path: Path, resource_type: str, folder: str, public_id: str) -> str:
    """Cloudinary Signed Upload API ile dosya yükler (ek SDK gerekmez)."""
    cloud_name = env_required("CLOUDINARY_CLOUD_NAME")
    api_key = env_required("CLOUDINARY_API_KEY")
    api_secret = env_required("CLOUDINARY_API_SECRET")

    timestamp = str(int(time.time()))
    params_to_sign = {
        "folder": folder,
        "overwrite": "true",
        "public_id": public_id,
        "timestamp": timestamp,
    }
    sign_str = "&".join(f"{k}={params_to_sign[k]}" for k in sorted(params_to_sign)) + api_secret
    signature = hashlib.sha1(sign_str.encode("utf-8")).hexdigest()

    url = f"https://api.cloudinary.com/v1_1/{cloud_name}/{resource_type}/upload"
    form_data = {
        **params_to_sign,
        "api_key": api_key,
        "signature": signature,
    }

    with file_path.open("rb") as f:
        resp = http_request_with_retry(
            "POST",
            url,
            data=form_data,
            files={"file": (file_path.name, f)},
            timeout=90,
        )
    secure_url = resp.json().get("secure_url")
    if not secure_url:
        raise RuntimeError(f"Cloudinary yanıtında secure_url yok: {resp.text[:300]}")
    return secure_url


def send_telegram_error(error_message: str) -> None:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        return

    run_url = ""
    if os.getenv("GITHUB_SERVER_URL") and os.getenv("GITHUB_REPOSITORY") and os.getenv("GITHUB_RUN_ID"):
        run_url = (
            f"\n🔗 Log: {os.getenv('GITHUB_SERVER_URL')}/"
            f"{os.getenv('GITHUB_REPOSITORY')}/actions/runs/{os.getenv('GITHUB_RUN_ID')}"
        )

    text = f"❌ Hukuk Otomasyon Botu Hata Verdi\n\nHata: {error_message[:900]}{run_url}"
    try:
        requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat_id, "text": text},
            timeout=15,
        )
    except Exception as exc:
        print(f"[Uyarı] Telegram hata bildirimi de gönderilemedi: {exc}")


def publish_instagram_reels(video_url: str, caption: str, music: dict | None = None) -> str:
    print("8/8 Instagram Reels taslağı oluşturuluyor ve yayınlanıyor...")
    ig_user_id = env_required("INSTAGRAM_USER_ID")
    access_token = env_required("INSTAGRAM_ACCESS_TOKEN")

    payload = {
        "media_type": "REELS",
        "video_url": video_url,
        "caption": caption,
        "access_token": access_token,
    }
    if music:
        # Müzik eklenemezse taslak hata verir ve hiçbir şey yayınlanmaz; sessiz video çıkmaz
        payload["audio_configuration"] = {
            "audio_id": str(music["audio_id"]),
            "audio_volume": music.get("muzik_sesi", 100),
            "video_volume": music.get("video_sesi", 100),
        }
    create_resp = http_request_with_retry(
        "POST",
        f"https://graph.facebook.com/{'v22.0' if music else 'v21.0'}/{ig_user_id}/media",
        json=payload,
        timeout=30,
    )
    creation_id = create_resp.json().get("id")
    if not creation_id:
        raise RuntimeError(f"Instagram taslak ID alınamadı: {create_resp.text[:300]}")

    for attempt in range(1, 13):
        time.sleep(10)
        status_resp = http_request_with_retry(
            "GET",
            f"https://graph.facebook.com/v21.0/{creation_id}",
            params={"fields": "status_code,status", "access_token": access_token},
            timeout=20,
        )
        status_data = status_resp.json()
        status_code = status_data.get("status_code")
        print(f"  Instagram video durumu ({attempt}/12): {status_code}")
        if status_code == "FINISHED":
            break
        if status_code in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram Reels işleme hatası: {status_data}")
    else:
        raise RuntimeError("Instagram Reels taslağı 2 dakika içinde hazır olmadı.")

    publish_resp = http_request_with_retry(
        "POST",
        f"https://graph.facebook.com/v21.0/{ig_user_id}/media_publish",
        retries=5,
        delay=5,
        json={"creation_id": creation_id, "access_token": access_token},
        timeout=30,
    )
    media_id = publish_resp.json().get("id")
    if not media_id:
        raise RuntimeError(f"Instagram yayın ID alınamadı: {publish_resp.text[:300]}")
    print(f"Instagram Reels yayınlandı. Media ID: {media_id}")
    return str(media_id)


def _wait_instagram_container(creation_id: str, access_token: str) -> None:
    for attempt in range(1, 13):
        status_data = http_request_with_retry(
            "GET",
            f"https://graph.facebook.com/v21.0/{creation_id}",
            params={"fields": "status_code,status", "access_token": access_token},
            timeout=20,
        ).json()
        status_code = status_data.get("status_code")
        print(f"  Instagram görsel durumu ({attempt}/12): {status_code}")
        if status_code == "FINISHED":
            return
        if status_code in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram görsel işleme hatası: {status_data}")
        time.sleep(5)
    raise RuntimeError("Instagram görsel taslağı 1 dakika içinde hazır olmadı.")


def publish_instagram_images(image_urls: list[str], caption: str) -> str:
    """Tek fotoğraf ya da kaydırmalı gönderi yayınlar."""
    print(f"Instagram fotoğraf gönderisi hazırlanıyor ({len(image_urls)} görsel)...")
    ig_user_id = env_required("INSTAGRAM_USER_ID")
    access_token = env_required("INSTAGRAM_ACCESS_TOKEN")

    def create(payload: dict) -> str:
        resp = http_request_with_retry(
            "POST",
            f"https://graph.facebook.com/v21.0/{ig_user_id}/media",
            json={**payload, "access_token": access_token},
            timeout=30,
        )
        creation_id = resp.json().get("id")
        if not creation_id:
            raise RuntimeError(f"Instagram taslak ID alınamadı: {resp.text[:300]}")
        _wait_instagram_container(creation_id, access_token)
        return str(creation_id)

    if len(image_urls) == 1:
        creation_id = create({"image_url": image_urls[0], "caption": caption})
    else:
        children = [create({"image_url": url, "is_carousel_item": True}) for url in image_urls]
        creation_id = create({"media_type": "CAROUSEL", "children": children, "caption": caption})

    # Yineleme yok: yanıt kaybolursa gönderi çıkmış olabilir, önce hesaba bakılır
    publish_resp = http_request_with_retry(
        "POST",
        f"https://graph.facebook.com/v21.0/{ig_user_id}/media_publish",
        retries=1,
        json={"creation_id": creation_id, "access_token": access_token},
        timeout=60,
    )
    media_id = publish_resp.json().get("id")
    if not media_id:
        raise RuntimeError(f"Instagram yayın ID alınamadı: {publish_resp.text[:300]}")
    print(f"Instagram fotoğraf gönderisi yayınlandı. Media ID: {media_id}")
    return str(media_id)


def publish_facebook_images(image_urls: list[str], caption: str) -> str:
    """Facebook Sayfasında bir ya da birden çok fotoğraflı gönderi yayınlar."""
    page_id = os.getenv("FACEBOOK_PAGE_ID", "").strip()
    page_token = os.getenv("FACEBOOK_PAGE_ACCESS_TOKEN", "").strip()
    if not page_id or not page_token:
        print("Facebook Page bilgileri tanımlı değil, Facebook gönderisi atlandı.")
        return ""

    print("Facebook fotoğraf gönderisi yayınlanıyor...")
    try:
        photo_ids = []
        for url in image_urls:
            resp = http_request_with_retry(
                "POST",
                f"https://graph.facebook.com/v21.0/{page_id}/photos",
                data={"url": url, "published": "false", "access_token": page_token},
                timeout=60,
            )
            photo_id = resp.json().get("id")
            if not photo_id:
                raise RuntimeError(f"Facebook fotoğraf ID alınamadı: {resp.text[:300]}")
            photo_ids.append(str(photo_id))
        # Yineleme yok: çift gönderi olmasın
        resp = http_request_with_retry(
            "POST",
            f"https://graph.facebook.com/v21.0/{page_id}/feed",
            retries=1,
            data={
                "message": caption,
                "attached_media": json.dumps([{"media_fbid": photo_id} for photo_id in photo_ids]),
                "access_token": page_token,
            },
            timeout=60,
        )
        post_id = resp.json().get("id")
        if not post_id:
            raise RuntimeError(f"Facebook gönderi ID alınamadı: {resp.text[:300]}")
        print(f"Facebook fotoğraf gönderisi yayınlandı. Gönderi ID: {post_id}")
        return str(post_id)
    except Exception as exc:
        print(f"[Uyarı] Facebook gönderisi doğrulanamadı, yeniden göndermeden önce sayfaya bakın: {exc}")
        send_telegram_error(f"Facebook fotoğraf uyarısı (Instagram yayınlandı): {exc}")
        return ""


def publish_facebook_reel(video_url: str, caption: str) -> str:
    """Facebook Sayfasına (OFG Hukuk Danışmanlık) Reels yayınlar (Keşfet + 35+ kitle için)."""
    page_id = os.getenv("FACEBOOK_PAGE_ID", "").strip()
    page_token = os.getenv("FACEBOOK_PAGE_ACCESS_TOKEN", "").strip()
    if not page_id or not page_token:
        print("Facebook Page bilgileri tanımlı değil, Facebook Reels atlandı.")
        return ""

    print("Facebook Reels yayınlanıyor (Keşfet + Sayfa)...")

    try:
        start_resp = http_request_with_retry(
            "POST",
            f"https://graph.facebook.com/v21.0/{page_id}/video_reels",
            data={"upload_phase": "start", "access_token": page_token},
            timeout=30,
        )
        start_data = start_resp.json()
        video_id = start_data.get("video_id")
        upload_url = start_data.get("upload_url")
        if not video_id or not upload_url:
            raise RuntimeError(f"Facebook Reels oturumu başlatılamadı: {start_resp.text[:300]}")

        http_request_with_retry(
            "POST",
            upload_url,
            headers={"Authorization": f"OAuth {page_token}", "file_url": video_url},
            timeout=60,
        )

        http_request_with_retry(
            "POST",
            f"https://graph.facebook.com/v21.0/{page_id}/video_reels",
            retries=5,
            delay=5,
            data={
                "upload_phase": "finish",
                "video_id": video_id,
                "video_state": "PUBLISHED",
                "description": caption,
                "access_token": page_token,
            },
            timeout=30,
        )
        print(f"Facebook Reels yayınlandı. Video ID: {video_id}")
        return str(video_id)
    except Exception as exc:
        print(f"[Uyarı] Facebook Reels yayınlanamadı (diğer kanallar etkilenmedi): {exc}")
        send_telegram_error(f"Facebook Reels uyarısı (Instagram yayınlandı): {exc}")
        return ""


def publish_article(article: dict, slug: str) -> str:
    """Onaylı makaleyi gulavukatlik.com'a ekler. Çift makale olmasın diye gönderim yinelenmez."""
    print("Site makalesi yayınlanıyor...")
    try:
        api_key = env_required("BLOG_API_KEY")
        cover_url = upload_to_cloudinary(
            ROOT_DIR / article["kapak_dosyasi"], "image", "hukuk-bot/blog-covers", f"blog-{slug}"
        )
        resp = http_request_with_retry(
            "POST",
            BLOG_API_URL,
            retries=1,
            headers={
                "X-API-KEY": api_key,
                "Accept": "application/json",
                "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
            },
            json={
                "title": article["baslik"],
                "summary": article["ozet"],
                "content_html": article["html"],
                "category": article["kategori"],
                "image_url": cover_url,
                "author": "omer",
            },
            timeout=60,
        )
        url = str(resp.json().get("url") or "").strip()
        if not url:
            raise RuntimeError(f"Site makale adresi döndürmedi: {resp.text[:250]}")
        print(f"Site makalesi yayınlandı: {url}")
        return url
    except Exception as exc:
        print(f"[Uyarı] Site makalesi doğrulanamadı, yeniden göndermeden önce siteye bakın: {exc}")
        send_telegram_error(f"Site makalesi uyarısı (Instagram yayınlandı): {exc}")
        return ""


def main() -> None:
    dry_run = os.getenv("DRY_RUN", "false").strip().lower() == "true"
    published = load_published_topics()
    # Avukat aynı gün ikinci bir paylaşımı açıkça istediyse; aynı başlık kontrolü yine geçerli
    second_ok = os.getenv("IKINCI_PAYLASIM", "false").strip().lower() == "true"
    if not dry_run and not second_ok:
        if already_published_today(published):
            raise RuntimeError("Bugün zaten yayın kaydı var, ikinci paylaşım yapılmadı.")
        ig_already, ig_existing_id = already_published_on_instagram_today()
        if ig_already:
            raise RuntimeError(f"Bugün Instagram'da zaten paylaşım var ({ig_existing_id}), ikinci paylaşım yapılmadı.")

    content = load_approved_content(published, dry_run)
    print(f"Konu: {content['gundem_konusu']} | Kanallar: {', '.join(content['kanallar'])}")
    article = content.get("makale")
    print(f"Makale: {article['baslik'] if article else 'yok'}")
    if dry_run:
        print("DRY_RUN=true: içerik ve medya doğrulandı, hiçbir yere gönderilmedi.")
        return

    slug = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    caption = content["instagram_caption"]
    images = content.get("gorseller")
    image_urls = [
        upload_to_cloudinary(ROOT_DIR / image["dosya"], "image", "hukuk-bot/gonderi", f"gonderi-{slug}-{no}")
        for no, image in enumerate(images or [], 1)
    ]
    if content.get("video_dosyasi"):
        video_url = upload_to_cloudinary(ROOT_DIR / content["video_dosyasi"], "video", "hukuk-bot/reels", f"reels-{slug}")
        instagram_media_id = publish_instagram_reels(video_url, caption, content.get("muzik"))
    else:
        instagram_media_id = publish_instagram_images(image_urls, caption)
    facebook_reel_id = ""
    article_url = ""
    try:
        if "facebook" in content["kanallar"]:
            facebook_reel_id = (
                publish_facebook_images(image_urls, caption) if images else publish_facebook_reel(video_url, caption)
            )
        if article:
            article_url = publish_article(article, slug)
    finally:
        save_published_topic(
            {
                "date": datetime.now(timezone.utc).isoformat(),
                "topic": content["gundem_konusu"],
                "cardTitle": content["kart_baslik"],
                "source": content["daire_ve_karar_no"],
                "instagramMediaId": instagram_media_id,
                "facebookReelId": facebook_reel_id,
                "blogTitle": article["baslik"] if article else "",
                "blogUrl": article_url,
            }
        )
    print("Tamamlandı ve arşive kaydedildi.")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"KRİTİK HATA: {exc}", file=sys.stderr)
        if os.getenv("DRY_RUN", "false").strip().lower() != "true":
            send_telegram_error(str(exc))
        sys.exit(1)
