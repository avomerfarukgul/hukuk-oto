import hashlib
import json
import os
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

import requests
from playwright.sync_api import sync_playwright

from template import render_card_html

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_FILE = ROOT_DIR / "data" / "published_topics.json"
AUDIO_FILE = ROOT_DIR / "assets" / "ofg-hukuk-fon.mp3"
OUTPUT_DIR = ROOT_DIR / "output"

RSS_URL = "https://news.google.com/rss?hl=tr&gl=TR&ceid=TR:tr"
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
DEFAULT_BLOG_API_URL = "https://gulavukatlik.com/yonetim/api-makale-ekle.php"
DEFAULT_IG_HANDLE = "@avukatomerfarukgul"
REELS_DURATION_SECONDS = 12


def env_required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"Eksik ortam değişkeni / GitHub Secret: {name}")
    return value


def http_request_with_retry(method: str, url: str, retries: int = 3, delay: int = 5, timeout: int = 30, **kwargs) -> requests.Response:
    last_error = None
    for attempt in range(1, retries + 1):
        try:
            resp = requests.request(method, url, timeout=timeout, **kwargs)
            if resp.status_code >= 500 or resp.status_code == 429:
                raise requests.HTTPError(f"HTTP {resp.status_code}: {resp.text[:300]}", response=resp)
            resp.raise_for_status()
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


def save_published_topic(record: dict) -> None:
    DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
    topics = load_published_topics()
    topics.insert(0, record)
    # Son 100 kaydı tut
    with DATA_FILE.open("w", encoding="utf-8") as f:
        json.dump(topics[:100], f, ensure_ascii=False, indent=2)


def fetch_rss_headlines(limit: int = 15) -> str:
    print("1/7 Türkiye gündemi RSS çekiliyor...")
    resp = http_request_with_retry("GET", RSS_URL, timeout=20)
    root = ET.fromstring(resp.content)
    titles = []
    for item in root.findall("./channel/item")[:limit]:
        title_el = item.find("title")
        if title_el is not None and title_el.text:
            titles.append(title_el.text.strip())
    if not titles:
        raise RuntimeError("Google News RSS kaynağından hiç başlık alınamadı.")
    return "\n".join(f"{idx}. {title}" for idx, title in enumerate(titles, start=1))


def generate_legal_content(basliklar: str, recent_topics: list[str]) -> dict:
    print("2/7 Gemini ile gündem + Yargıtay içtihadı üretiliyor...")
    api_key = env_required("GEMINI_API_KEY")
    model = os.getenv("GEMINI_MODEL", DEFAULT_GEMINI_MODEL).strip() or DEFAULT_GEMINI_MODEL

    tekrar_kurali = ""
    if recent_topics:
        liste = "\n- ".join(recent_topics[:30])
        tekrar_kurali = (
            "\n\nDAHA ÖNCE PAYLAŞILAN KONULAR "
            "(bunları, aynı olayı VEYA aynı ana hukuk temasını/başlığını KESİNLİKLE tekrar seçme):\n- "
            + liste
        )

    prompt = (
        "Aşağıda bugünün Türkiye gündem başlıkları var:\n\n"
        f"{basliklar}{tekrar_kurali}\n\n"
        "Görevin:\n"
        "1) Bu başlıklardan hukuki boyutu en güçlü olan 1 konuyu seç (spor ve magazin hariç; "
        "kira, iş hukuku, aile, ceza, tüketici, bilişim, trafik vb. öncelikli). Daha önce paylaşılan konulardan farklı bir konu seç.\n"
        "2) Bu konuyla doğrudan ilgili bilinen, gerçek bir Yargıtay içtihadı/ilkesi bul. "
        "Emin olmadığın Esas/Karar numarasını uydurma; emin değilsen sadece ilgili Daire ve yerleşik içtihat ilkesini yaz.\n"
        "3) Yazım ve Baro kuralları: Bu metin bizzat Av. Ömer Faruk Gül'ün kurumsal sayfasından paylaşılıyor. "
        "İmla hatasız, sade, ciddi ve akıcı Türkçe kullan. Asla 'avukatımdan', 'bir avukata danışın', "
        "'hukuki destek alın' veya 'profesyonel hukuki danışmanlık alınması tavsiye edilir' gibi ifadeler kullanma. "
        "TBB Reklam Yasağı Yönetmeliğine tam uyumlu, yalnızca bilgilendirme amaçlı bir dil kullan.\n"
        "4) ÇOK ÖNEMLİ AYRIM:\n"
        "- Instagram alanlarında (kart_baslik, kart_ozet, instagram_caption ve hashtaglerde) KESİNLİKLE "
        "şehir veya ilçe adı (Kocaeli, Gebze, İzmit, Kartepe vb.) GEÇMESİN. Instagram tamamen genel hukuk bilgilendirmesi olsun.\n"
        "- Şehir/ilçe kelimeleri ('Kocaeli', 'Gebze', 'İzmit', 'Kartepe') SADECE web sitesi makalesinde (blog_html) "
        "doğal ve bilgilendirici bağlamda geçsin (400-500 kelime, <h2> ve <p> etiketleriyle temiz HTML).\n"
        "5) Yanıtını SADECE aşağıdaki geçerli JSON formatında ver, başına veya sonuna başka metin ekleme:\n"
        '{"gundem_konusu":"Seçilen gündem konusu (kısa)",'
        '"kart_baslik":"Instagram görseli için çarpıcı, 5-8 kelimelik başlık (şehir adı yok)",'
        '"daire_ve_karar_no":"Örn: Yargıtay 9. Hukuk Dairesi | Emsal İçtihat",'
        '"kart_ozet":"Görselin ortasında görünecek, imla hatasız ve net 2-3 cümlelik karar özeti (maksimum 260 karakter, şehir adı yok)",'
        '"instagram_caption":"Instagram açıklaması (şehir/ilçe adı ve şehir hashtagi KESİNLİKLE yok): Gündem bağlantısı + olay özeti + Yargıtay gerekçesi + \'Bu paylaşım genel bilgilendirme amaçlıdır, hukuki mütalaa niteliği taşımaz.\' + 5-7 genel hukuk hashtagi",'
        '"kaynak_url":"https://karararama.yargitay.gov.tr",'
        '"blog_baslik":"SEO uyumlu makale başlığı (60-75 karakter)",'
        '"blog_kategori":"Örn: İş Hukuku, Kira Hukuku, Ceza Hukuku, Aile Hukuku, Tüketici Hukuku",'
        '"blog_ozet":"Makale için 2 cümlelik SEO özeti (maksimum 220 karakter)",'
        '"blog_html":"<h2>...</h2><p>...</p>... (400-500 kelimelik tam SEO makalesi, Kocaeli/Gebze/İzmit/Kartepe sadece burada geçecek, sonunda yalnızca \'Bu paylaşım genel bilgilendirme amaçlıdır, hukuki mütalaa niteliği taşımaz.\' notu)"}'
    )

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    payload = {
        "generationConfig": {"responseMimeType": "application/json"},
        "contents": [{"parts": [{"text": prompt}]}],
    }
    resp = http_request_with_retry(
        "POST",
        url,
        headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
        json=payload,
        timeout=60,
    )
    body = resp.json()
    raw_text = (
        body.get("candidates", [{}])[0]
        .get("content", {})
        .get("parts", [{}])[0]
        .get("text", "")
    )
    cleaned = re.sub(r"```json|```", "", raw_text, flags=re.IGNORECASE).strip()
    if not cleaned:
        raise RuntimeError("Gemini yanıtından metin ayıklanamadı.")

    data = json.loads(cleaned)
    required_fields = [
        "gundem_konusu",
        "kart_baslik",
        "daire_ve_karar_no",
        "kart_ozet",
        "instagram_caption",
        "blog_baslik",
        "blog_html",
    ]
    for field in required_fields:
        if not data.get(field):
            raise RuntimeError(f"Gemini JSON çıktısında eksik alan: {field}")

    data.setdefault("kaynak_url", "https://karararama.yargitay.gov.tr")
    data.setdefault("blog_kategori", "Hukuk")
    data.setdefault("blog_ozet", data["kart_ozet"][:220])
    return data


def render_card_png(content: dict, png_path: Path) -> None:
    print("3/7 HTML kartı 1080x1350 PNG görsele çevriliyor (Playwright)...")
    sayfa_adi = os.getenv("IG_HANDLE", DEFAULT_IG_HANDLE).strip() or DEFAULT_IG_HANDLE
    html_str = render_card_html(
        kart_baslik=content["kart_baslik"],
        daire_ve_karar_no=content["daire_ve_karar_no"],
        kart_ozet=content["kart_ozet"],
        sayfa_adi=sayfa_adi,
    )
    png_path.parent.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1080, "height": 1350}, device_scale_factor=1)
        page.set_content(html_str, wait_until="load")
        page.screenshot(path=str(png_path), full_page=False)
        browser.close()


def render_reels_mp4(png_path: Path, mp4_path: Path) -> None:
    print("4/7 1080x1920 Reels videosu üretiliyor (FFmpeg)...")
    if not AUDIO_FILE.exists():
        raise RuntimeError(f"Fon müziği dosyası bulunamadı: {AUDIO_FILE}")

    mp4_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg",
        "-y",
        "-loop", "1",
        "-i", str(png_path),
        "-i", str(AUDIO_FILE),
        "-t", str(REELS_DURATION_SECONDS),
        "-vf", "pad=1080:1920:(ow-iw)/2:(oh-ih)/2:color=#0b1628,format=yuv420p",
        "-c:v", "libx264",
        "-tune", "stillimage",
        "-r", "30",
        "-c:a", "aac",
        "-b:a", "128k",
        "-ar", "44100",
        "-shortest",
        "-movflags", "+faststart",
        str(mp4_path),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"FFmpeg hata verdi: {result.stderr[-500:]}")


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


def send_telegram_preview(png_path: Path, content: dict) -> None:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        print("Telegram bilgileri tanımlı değil, önizleme atlandı.")
        return

    caption = (
        f"📌 Gündem: {content['gundem_konusu']}\n"
        f"⚖️ {content['daire_ve_karar_no']}\n"
        f"🔗 Kaynak: {content['kaynak_url']}\n\n"
        f"{content['instagram_caption'][:750]}"
    )
    url = f"https://api.telegram.org/bot{token}/sendPhoto"
    try:
        with png_path.open("rb") as photo_file:
            http_request_with_retry(
                "POST",
                url,
                data={"chat_id": chat_id, "caption": caption[:1024]},
                files={"photo": (png_path.name, photo_file, "image/png")},
                timeout=30,
            )
        print("Telegram önizlemesi gönderildi.")
    except Exception as exc:
        print(f"[Uyarı] Telegram önizleme gönderilemedi (akış devam ediyor): {exc}")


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


def publish_instagram_reels(video_url: str, caption: str) -> str:
    print("6/7 Instagram Reels taslağı oluşturuluyor ve yayınlanıyor...")
    ig_user_id = env_required("INSTAGRAM_USER_ID")
    access_token = env_required("INSTAGRAM_ACCESS_TOKEN")

    create_resp = http_request_with_retry(
        "POST",
        f"https://graph.facebook.com/v21.0/{ig_user_id}/media",
        json={
            "media_type": "REELS",
            "video_url": video_url,
            "caption": caption,
            "access_token": access_token,
        },
        timeout=30,
    )
    creation_id = create_resp.json().get("id")
    if not creation_id:
        raise RuntimeError(f"Instagram taslak ID alınamadı: {create_resp.text[:300]}")

    # Container hazır olana kadar en fazla 12 kez (2 dk) kontrol et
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


def publish_blog_article(content: dict, image_url: str) -> str:
    print("7/7 Web sitesinde makale yayınlanıyor (gulavukatlik.com)...")
    api_url = os.getenv("BLOG_API_URL", DEFAULT_BLOG_API_URL).strip() or DEFAULT_BLOG_API_URL
    api_key = env_required("BLOG_API_KEY")

    payload = {
        "title": content["blog_baslik"],
        "summary": content["blog_ozet"],
        "content_html": content["blog_html"],
        "category": content["blog_kategori"],
        "image_url": image_url,
        "author": os.getenv("BLOG_AUTHOR", "omer").strip() or "omer",
    }
    resp = http_request_with_retry(
        "POST",
        api_url,
        headers={"X-API-KEY": api_key, "Content-Type": "application/json"},
        json=payload,
        timeout=30,
    )
    blog_url = resp.json().get("url", "")
    print(f"Web makalesi yayınlandı: {blog_url}")
    return blog_url


def main() -> None:
    dry_run = os.getenv("DRY_RUN", "false").strip().lower() == "true"
    today_slug = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    png_path = OUTPUT_DIR / f"card-{today_slug}.png"
    mp4_path = OUTPUT_DIR / f"reels-{today_slug}.mp4"

    published = load_published_topics()
    recent_topics = [f"{row['topic']} ({row['cardTitle']})" if row.get("cardTitle") else row["topic"] for row in published if row.get("topic")]

    basliklar = fetch_rss_headlines(limit=15)
    content = generate_legal_content(basliklar, recent_topics)
    print(f"Seçilen konu: {content['gundem_konusu']}")

    render_card_png(content, png_path)
    render_reels_mp4(png_path, mp4_path)

    if dry_run:
        print("DRY_RUN=true olduğu için Cloudinary / Telegram / Instagram / Web adımları atlandı.")
        print(f"Üretilen dosyalar: {png_path} ve {mp4_path}")
        return

    print("5/7 Görsel ve video Cloudinary'ye yükleniyor...")
    image_url = upload_to_cloudinary(png_path, "image", "hukuk-bot/cards", f"card-{today_slug}")
    video_url = upload_to_cloudinary(mp4_path, "video", "hukuk-bot/reels", f"reels-{today_slug}")
    print(f"Cloudinary görsel: {image_url}")
    print(f"Cloudinary video: {video_url}")

    send_telegram_preview(png_path, content)
    instagram_media_id = publish_instagram_reels(video_url, content["instagram_caption"])
    blog_url = publish_blog_article(content, image_url)

    save_published_topic(
        {
            "date": datetime.now(timezone.utc).isoformat(),
            "topic": content["gundem_konusu"],
            "cardTitle": content["kart_baslik"],
            "blogTitle": content["blog_baslik"],
            "blogUrl": blog_url,
            "instagramMediaId": instagram_media_id,
            "imageUrl": image_url,
        }
    )
    print("Tüm adımlar başarıyla tamamlandı ve konu arşive kaydedildi.")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"KRİTİK HATA: {exc}", file=sys.stderr)
        if os.getenv("DRY_RUN", "false").strip().lower() != "true":
            send_telegram_error(str(exc))
        sys.exit(1)
