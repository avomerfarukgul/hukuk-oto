from __future__ import annotations

import asyncio
import base64
import hashlib
import html
import json
import math
import os
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
from playwright.sync_api import sync_playwright

from template import (
    render_blog_cover_html,
    render_card_html,
    render_reels_scene_html,
)

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_FILE = ROOT_DIR / "data" / "published_topics.json"
AUDIO_FILE = ROOT_DIR / "assets" / "ofg-hukuk-fon.mp3"
OUTPUT_DIR = ROOT_DIR / "output"

X_TRENDS_URLS = [
    "https://getdaytrends.com/turkey/",
    "https://trends24.in/turkey/",
]
RSS_FEEDS = [
    ("TRT Haber", "https://www.trthaber.com/sondakika.rss"),
    ("Anadolu Ajansı", "https://www.aa.com.tr/tr/rss/default?cat=guncel"),
    ("Habertürk", "https://www.haberturk.com/rss/manset.xml"),
    ("CNN Türk", "https://www.cnnturk.com/feed/rss/turkiye/news"),
    ("BBC Türkçe", "https://feeds.bbci.co.uk/turkce/rss.xml"),
    ("Google News", "https://news.google.com/rss?hl=tr&gl=TR&ceid=TR:tr"),
]
RSS_HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "application/rss+xml, application/xml, text/xml, */*",
}
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
GEMINI_FALLBACK_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.8-flash",
    "gemini-3.1-flash-lite",
    "gemini-4-hydrogen",
]
GEMINI_TTS_MODELS = [
    "gemini-3.8-flash-lite-tts",
    "gemini-3.8-flash-tts",
]
GEMINI_IMAGE_MODELS = [
    "gemini-3.1-flash-lite-image",
    "gemini-3.1-flash-image",
    "gemini-nano-banana-2.1",
]
WIKIMEDIA_HEADERS = {
    "User-Agent": "GulHukukBilgiBot/1.0 (https://gulavukatlik.com; info@gulavukatlik.com) python-requests/2.32",
    "Accept": "application/json, image/*, */*",
}
WIKIMEDIA_THEME_QUERIES = {
    "kira": "apartment keys wooden door interior",
    "is": "modern office desk laptop document",
    "bilisim": "smartphone credit card dark desk",
    "trafik": "car headlights highway night traffic",
    "tuketici": "parcel delivery cardboard box shopping",
    "aile": "modern living room warm lamp interior",
    "miras": "house architecture garden residential",
    "ceza": "courthouse columns architecture building",
}
DEFAULT_BLOG_API_URL = "https://gulavukatlik.com/yonetim/api-makale-ekle.php"
DEFAULT_IG_HANDLE = "@avukatomerfarukgul"
SCENE_XFADE_SECONDS = 0.28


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


def fix_turkish_title(title: str) -> str:
    """Başlıklardaki soru ekleri, bağlaçlar ve çift soru kalıplarını Türkçe imlaya göre düzeltir."""
    fixed = str(title).strip()
    fixed = re.sub(
        r"(?<=\s)(Mı|Mi|Mu|Mü|Mıdır|Midir|Mudur|Müdür|Mısınız|Misiniz)(?=[\s\?!.,]|$)",
        lambda m: _tr_lower(m.group(1)),
        fixed,
    )
    fixed = re.sub(
        r"(?<=\s)(Ve|Veya|İle|Ya Da|De|Da)(?=\s)",
        lambda m: _tr_lower(m.group(1)),
        fixed,
    )
    has_question_word = bool(
        re.search(
            r"\b(hangi|nasıl|nelerdir|nedir|neden|niçin|kaç|kimler|nerede|ne zaman|ne yapılır|ne olur|ne kadar)\b",
            _tr_lower(fixed),
        )
    )
    if has_question_word:
        fixed = re.sub(r"\s+(mı|mi|mu|mü)\s*\?$", "?", fixed)
    if not fixed.endswith("?") and (
        has_question_word
        or re.search(r"\b(nedir|nelerdir|mıdır|midir|mudur|müdür|mı|mi|mu|mü)$", _tr_lower(fixed))
    ):
        fixed = fixed.rstrip(".") + "?"
    return fixed


def sanitize_category(value: str, fallback: str = "Hukuk") -> str:
    """Gemini'nin şema örneğini veya aşırı uzun kategori metnini döndürmesini engeller."""
    cleaned = str(value or "").strip()
    if not cleaned or "(" in cleaned or "örn:" in _tr_lower(cleaned) or len(cleaned) > 35:
        return fallback
    return cleaned


def sanitize_theme(value: str, kategori: str = "") -> str:
    raw = _tr_lower(value).strip()
    if raw in WIKIMEDIA_THEME_QUERIES:
        return raw
    kat_l = _tr_lower(kategori)
    if "kira" in kat_l or "konut" in kat_l or "gayrimenkul" in kat_l or "eşya" in kat_l:
        return "kira"
    if "iş" in kat_l:
        return "is"
    if "bilişim" in kat_l or "banka" in kat_l:
        return "bilisim"
    if "trafik" in kat_l or "sigorta" in kat_l:
        return "trafik"
    if "tüketici" in kat_l:
        return "tuketici"
    if "aile" in kat_l:
        return "aile"
    if "miras" in kat_l:
        return "miras"
    return "ceza"


def _prepare_spoken_turkish(text: str) -> str:
    """Seslendirmede kısaltmaların harf harf okunmasını önler ve doğal tonlama sağlar."""
    s = str(text or "").strip()
    replacements = [
        (r"\bTBK\b", "Türk Borçlar Kanunu"),
        (r"\bTCK\b", "Türk Ceza Kanunu"),
        (r"\bTMK\b", "Türk Medeni Kanunu"),
        (r"\bTKHK\b", "Tüketici Kanunu"),
        (r"\bİİK\b", "İcra ve İflas Kanunu"),
        (r"\bSGK\b", "Sosyal Güvenlik Kurumu"),
        (r"\bIBAN\b", "iban"),
        (r"\bTL\b", "Türk lirası"),
        (r"\bvb\.", "ve benzeri"),
        (r"\börn\.", "örneğin"),
    ]
    for pat, rep in replacements:
        s = re.sub(pat, rep, s)
    s = re.sub(r"\s+", " ", s).strip()
    if s and s[-1] not in ".?!":
        s += "."
    return s


_GENERIC_STOPWORDS = {
    "hukuk", "hukuku", "hukuki", "yargıtay", "kararı", "kararları", "içtihat",
    "sorumluluk", "sorumluluğu", "yasal", "haklar", "hakları", "esaslar", "boyutu",
    "üzerine", "hakkında", "görevi", "türkiye", "gündem", "haber", "haberleri",
    "son dakika", "davası", "davaları", "cezai", "idari", "genel", "özel",
    "kullanım", "kullanımı", "sınırları", "tespiti", "tespitinde", "artışı",
}


def _extract_keywords(text: str) -> set[str]:
    words = re.findall(r"[a-zçğıöşü]{5,}", _tr_lower(text))
    return {w[:6] for w in words if w not in _GENERIC_STOPWORDS}


def fetch_x_turkey_trends(limit: int = 20) -> list[str]:
    """X (Twitter) Türkiye gündem başlıklarını ücretsiz aynalardan çeker."""
    for url in X_TRENDS_URLS:
        try:
            resp = http_request_with_retry("GET", url, retries=2, delay=2, timeout=12, headers=RSS_HEADERS)
            body = resp.text
            trends = re.findall(r'href="/turkey/trend/[^"]+"[^>]*>([^<]+)</a>', body)
            if not trends:
                trends = re.findall(r'<a[^>]+href="https://twitter\.com/search\?[^"]+"[^>]*>([^<]+)</a>', body)
            cleaned = []
            seen = set()
            for raw in trends:
                t = html.unescape(raw).strip()
                norm = _tr_lower(t)
                if t and len(t) >= 3 and norm not in seen:
                    seen.add(norm)
                    cleaned.append(t)
                if len(cleaned) >= limit:
                    break
            if cleaned:
                print(f"  X Türkiye Gündemi ({url}): {len(cleaned)} trend alındı.")
                return cleaned
        except Exception as exc:
            print(f"  [Uyarı] X trend kaynağı atlandı ({url}): {exc}")
    return []


def fetch_rss_headlines(recent_topics: list[str], limit: int = 24) -> str:
    """Tüm Türk haber RSS kaynaklarını + X Türkiye gündemini tek havuzda toplayıp ortak gündem skoruna göre sıralar."""
    print("1/8 Tüm haber kaynakları + X Türkiye gündemi ortak havuzda toplanıyor...")
    entries = []
    seen_norm = set()

    for source_name, url in RSS_FEEDS:
        try:
            resp = http_request_with_retry("GET", url, retries=2, delay=3, timeout=15, headers=RSS_HEADERS)
            root = ET.fromstring(resp.content)
            items = root.findall(".//item") or root.findall(".//{http://www.w3.org/2005/Atom}entry")
            added = 0
            for item in items[:15]:
                title_el = item.find("title")
                if title_el is None:
                    title_el = item.find("{http://www.w3.org/2005/Atom}title")
                if title_el is not None and title_el.text:
                    title_text = title_el.text.strip()
                    norm = _tr_lower(title_text)
                    if title_text and norm not in seen_norm:
                        seen_norm.add(norm)
                        entries.append((title_text, source_name, _extract_keywords(title_text)))
                        added += 1
            if added:
                print(f"  {source_name}: {added} başlık havuza eklendi.")
        except Exception as exc:
            print(f"  [Uyarı] {source_name} RSS atlandı: {exc}")

    if not entries:
        raise RuntimeError("Hiçbir Türk haber RSS kaynağından başlık alınamadı.")

    x_trends = fetch_x_turkey_trends(limit=20)
    x_trend_kws = set()
    for tr in x_trends:
        x_trend_kws |= _extract_keywords(tr.lstrip("#"))

    recent_kw_sets = [_extract_keywords(t) for t in recent_topics[:14]]
    recent_kw_sets = [kws for kws in recent_kw_sets if kws]

    scored = []
    skipped_count = 0
    for idx, (title_text, source_name, kws) in enumerate(entries):
        if any(len(kws & past_kws) >= 2 for past_kws in recent_kw_sets):
            skipped_count += 1
            continue

        matching_sources = {source_name}
        if kws:
            for _, other_source, other_kws in entries:
                if other_source != source_name and len(kws & other_kws) >= 2:
                    matching_sources.add(other_source)

        in_x_trend = bool(kws and (kws & x_trend_kws))
        consensus_score = len(matching_sources) * 2 + (2 if in_x_trend else 0)
        scored.append((consensus_score, -idx, title_text, source_name, len(matching_sources), in_x_trend))

    if skipped_count:
        print(f"  Arşivle çakışan {skipped_count} haber başlığı otomatik elendi.")

    if len(scored) < 5:
        scored = [(2, -i, t, s, 1, False) for i, (t, s, _) in enumerate(entries[:limit])]

    scored.sort(reverse=True)
    top_items = scored[:limit]

    lines = []
    for rank, (_, _, title_text, source_name, src_count, in_x) in enumerate(top_items, start=1):
        badges = []
        if src_count >= 2:
            badges.append(f"{src_count} kaynakta ortak")
        if in_x:
            badges.append("X gündeminde")
        tag = f" [{' • '.join(badges)}]" if badges else ""
        lines.append(f"{rank}. {title_text} ({source_name}){tag}")

    pool_text = "\n".join(lines)
    if x_trends:
        pool_text += "\n\nX (TWITTER) TÜRKİYE GÜNDEMİ (İlk 20 Trend):\n- " + "\n- ".join(x_trends)
    return pool_text


def generate_legal_content(basliklar: str, recent_topics: list[str]) -> dict:
    print("2/8 Gemini ile yüksek izlenme odaklı gündem + 4 sahneli Yargıtay Reels metni üretiliyor...")
    api_key = env_required("GEMINI_API_KEY")
    primary_model = os.getenv("GEMINI_MODEL", DEFAULT_GEMINI_MODEL).strip() or DEFAULT_GEMINI_MODEL
    candidate_models = [primary_model] + [m for m in GEMINI_FALLBACK_MODELS if m != primary_model]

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
        "1) SERT KONU FİLTRESİ (BELEDİYE TARİFESİ / İDARE HUKUKU / SINAV SORUSU KESİNLİKLE YASAK):\n"
        "- Milletvekili/meclis hakları, siyasi parti polemikleri, belediye ulaşım/akbil/su indirimleri, tek bir şehre özgü "
        "belediye kararları, İdare Hukuku / idari yargı iptalleri, kamu görevlisi iç soruşturmaları, uluslararası öğrenci "
        "bürokrasisi, dış politika, spor ve magazin konularını KESİNLİKLE SEÇME!\n"
        "- YALNIZCA tüm Türkiye'de her vatandaşın başına gelebilecek ÖZEL HUKUK veya BİREYSEL CEZA HUKUKU konularından "
        "(İş Hukuku, Kira Hukuku, Bilişim/IBAN/Banka Dolandırıcılığı, Tüketici Hukuku, Trafik/Kasko/Araç Değer Kaybı, "
        "Aile/Boşanma/Nafaka, Miras/Tapu) gündemle bağlantılı EN ÇARPICI 1 somut uyuşmazlığı seç.\n"
        "2) YARGITAY İÇTİHADI VE DOĞRU TERMİNOLOJİ:\n"
        "- Bu konuyla doğrudan ilgili gerçek, yerleşik bir YARGITAY Hukuk veya Ceza Dairesi içtihadını seç (Danıştay/İdare "
        "Mahkemesi değil, doğrudan Yargıtay uygulaması olsun). Emin olmadığın Esas/Karar numarasını uydurma.\n"
        "3) TBB REKLAM YASAĞI YÖNETMELİĞİ (SIFIR TAVİZ):\n"
        "- Paylaşım YALNIZCA kamuyu genel hukuki bilgilendirme amaçlıdır. ASLA reklam, iş temini, müvekkil çekme, övünme "
        "veya yönlendirme cümlesi kullanma.\n"
        "- KESİNLİKLE YASAK İFADELER: 'avukatımdan', 'bir avukata danışın', 'hukuki destek alın', 'profesyonel destek', "
        "'bize ulaşın', 'DM atın', 'iletişime geçin', 'randevu alın', 'büromuz', 'ofisimiz', 'uzman ekibimiz', 'en iyi', "
        "'kesin kazanırsınız', 'takip edin', 'kaydetmeyi unutmayın', 'arkadaşını etiketle', 'ŞOK!', 'YANDI!'.\n"
        "4) 4 SAHNELİ HIZLI VE VURUCU REELS SENARYOSU (TOPLAM 15-18 SANİYE OLACAK ŞEKİLDE ÇOK KISA CÜMLELER):\n"
        "- 'Hukuki açıdan titizlikle incelenmektedir', 'önem arz etmektedir', 'uyarınca' gibi ağır resmi klişeler YASAK.\n"
        "- kart_baslik (Sahne 1 Kanca): Vatandaşın kaydırmayı durduracağı net, merak uyandıran günlük hayat sorusu "
        "(5-8 kelime; şehir adı yok; örn: 'Arkadaşınıza IBAN verirseniz ne olur?', 'İstifa eden işçi kıdem tazminatı alabilir mi?', "
        "'İkinci el araçta gizli kusur çıkarsa ne yapılır?'). 'Hangi/Nasıl/Nedir' ile kurulan sorularda asla 'mı/mi' ekleme.\n"
        "- vurgu_kelime: kart_baslik içinde BİREBİR geçen en çarpıcı 2-3 kelime.\n"
        "- sahne_2_yanilgi (Sahne 2 - Yanılgı): EN FAZLA 9-12 KELİME (maks. 85 karakter)! İnsanların bu konuda doğru sandığı yaygın hata.\n"
        "- sahne_3_kural (Sahne 3 - Yargıtay Kuralı): EN FAZLA 10-13 KELİME (maks. 95 karakter)! Yargıtay'ın net ve sade kuralı.\n"
        "- sahne_4_istisna (Sahne 4 - Kritik Şart): EN FAZLA 10-13 KELİME (maks. 95 karakter)! Hak kaybını önleyen kritik süre, ispat veya istisna.\n"
        "5) ŞEHİR / İLÇE AYRIMI VE KAPSAMLI WEB MAKALESİ (blog_html EN AZ 600 KELİME ZORUNLU):\n"
        "- Instagram/Reels/X alanlarında KESİNLİKLE şehir veya ilçe adı (İstanbul, Ankara, Kocaeli, Gebze, İzmit vb.) GEÇMESİN.\n"
        "- blog_html KISA OLMASIN! En az 600-800 kelime uzunluğunda, doyurucu paragraflarla yazılmış, 4 adet <h2> alt başlık, "
        "ilgili kanun çerçevesi (4857 sayılı İş Kanunu, 6098 sayılı TBK, 6502 sayılı TKHK, 5237 sayılı TCK, 4721 sayılı TMK vb.), "
        "<ul><li> madde işaretli pratik özet ve en altta <h2>Sıkça Sorulan Sorular</h2> altında 3 adet detaylı soru-cevap "
        "(<h3> ve <p>) içersin. 'Kocaeli' yalnızca blog_html içinde en fazla 1-2 kez doğal bağlamda ve reklamsız geçsin.\n"
        "6) Yanıtını SADECE aşağıdaki geçerli JSON formatında ver:\n"
        '{"gundem_konusu":"Seçilen somut gündem konusu",'
        '"kategori":"İş Hukuku",'
        '"gorsel_tema":"kira veya is veya bilisim veya trafik veya tuketici veya aile veya miras veya ceza",'
        '"gorsel_prompt":"10-word English description of dark moody editorial photo symbolizing the topic, no faces, no text",'
        '"kart_baslik":"5-8 kelimelik merak uyandıran günlük hayat hukuk sorusu?",'
        '"vurgu_kelime":"kart_baslik içinden 2-3 kelime",'
        '"sahne_2_yanilgi":"Çoğu kişinin bu konuda doğru sandığı yaygın yanılgıyı anlatan 10-14 kelimelik tek cümle.",'
        '"sahne_3_kural":"Yargıtay\'ın bu konudaki net ve somut kuralını anlatan 11-16 kelimelik tek cümle.",'
        '"sahne_4_istisna":"Vatandaşın bilmesi gereken kritik şartı, süreyi veya istisnayı anlatan 11-16 kelimelik tek cümle.",'
        '"daire_ve_karar_no":"Yargıtay 9. Hukuk Dairesi • Yerleşik İçtihat",'
        '"kart_ozet":"Telegram özet kartı için Yargıtay\'ın somut kuralını anlatan 2 kısa cümle (maks. 220 karakter)",'
        '"pratik_sonuc":"Telegram özet kartı için kritik istisna/şart (maks. 170 karakter)",'
        '"instagram_caption":"Okunaklı 3 kısa paragraf (şehir/ilçe adı, reklam ve etkileşim dilenciliği KESİNLİKLE yok): 1) Günlük hayattaki somut sorun 2) Yargıtay\'ın net ölçütü ve şartları 3) Pratik hukuki sınır + \'Bu paylaşım genel bilgilendirme amaçlıdır, hukuki mütalaa niteliği taşımaz.\' + 5-7 genel hukuk hashtagi",'
        '"kaynak_url":"https://karararama.yargitay.gov.tr",'
        '"blog_baslik":"SEO uyumlu bilgilendirici makale başlığı (55-72 karakter)",'
        '"blog_kategori":"İş Hukuku",'
        '"blog_ozet":"Makale için 2 cümlelik net SEO özeti (maks. 220 karakter)",'
        '"blog_html":"<h2>...</h2><p>...</p><ul><li>...</li></ul><h2>Sıkça Sorulan Sorular</h2><h3>...</h3><p>...</p>...",'
        '"x_tweet_1":"X 1. ana tweet (maks. 260 karakter, LİNK YOK, HASHTAG YOK, ŞEHİR ADI YOK): Konuyu doğal ve çarpıcı Türkçe ile anlatan 2-3 cümlelik hukuki tespit",'
        '"x_tweet_2":"X 2. tweet yanıtı (maks. 260 karakter, LİNK YOK, HASHTAG YOK, ŞEHİR ADI YOK): Yargıtay\'ın somut kuralı ve kritik istisnası"}'
    )

    response_schema = {
        "type": "OBJECT",
        "properties": {
            "gundem_konusu": {"type": "STRING"},
            "kategori": {"type": "STRING"},
            "gorsel_tema": {"type": "STRING"},
            "gorsel_prompt": {"type": "STRING"},
            "kart_baslik": {"type": "STRING"},
            "vurgu_kelime": {"type": "STRING"},
            "sahne_2_yanilgi": {"type": "STRING"},
            "sahne_3_kural": {"type": "STRING"},
            "sahne_4_istisna": {"type": "STRING"},
            "daire_ve_karar_no": {"type": "STRING"},
            "kart_ozet": {"type": "STRING"},
            "pratik_sonuc": {"type": "STRING"},
            "instagram_caption": {"type": "STRING"},
            "kaynak_url": {"type": "STRING"},
            "blog_baslik": {"type": "STRING"},
            "blog_kategori": {"type": "STRING"},
            "blog_ozet": {"type": "STRING"},
            "blog_html": {"type": "STRING"},
            "x_tweet_1": {"type": "STRING"},
            "x_tweet_2": {"type": "STRING"},
        },
        "required": [
            "gundem_konusu",
            "kategori",
            "gorsel_tema",
            "gorsel_prompt",
            "kart_baslik",
            "vurgu_kelime",
            "sahne_2_yanilgi",
            "sahne_3_kural",
            "sahne_4_istisna",
            "daire_ve_karar_no",
            "kart_ozet",
            "pratik_sonuc",
            "instagram_caption",
            "blog_baslik",
            "blog_kategori",
            "blog_ozet",
            "blog_html",
            "x_tweet_1",
            "x_tweet_2",
        ],
    }

    payload = {
        "generationConfig": {
            "responseMimeType": "application/json",
            "responseSchema": response_schema,
            "maxOutputTokens": 8192,
        },
        "contents": [{"parts": [{"text": prompt}]}],
    }
    data = None
    last_gemini_exc = None
    for model_name in candidate_models:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent"
        for parse_attempt in range(1, 3):
            try:
                resp = http_request_with_retry(
                    "POST",
                    url,
                    retries=3,
                    delay=8,
                    headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
                    json=payload,
                    timeout=60,
                )
                body = resp.json()
                parts = body.get("candidates", [{}])[0].get("content", {}).get("parts", [])
                raw_text = "".join(str(p.get("text", "")) for p in parts if isinstance(p, dict) and not p.get("thought"))
                cleaned = re.sub(r"```json|```", "", raw_text, flags=re.IGNORECASE).strip()
                if not cleaned:
                    raise RuntimeError("Gemini yanıtından metin ayıklanamadı.")
                parsed = json.loads(cleaned, strict=False)
                if not isinstance(parsed, dict):
                    raise RuntimeError("Gemini yanıtı JSON nesnesi değil.")
                data = parsed
                if model_name != primary_model:
                    print(f"  [Bilgi] Yedek Gemini modeliyle içerik üretildi: {model_name}")
                break
            except Exception as exc:
                last_gemini_exc = exc
                print(f"  [Uyarı] Gemini ({model_name}, deneme {parse_attempt}/2) hatası: {exc}")
                time.sleep(3)
        if data is not None:
            break

    if data is None:
        raise RuntimeError(f"Tüm Gemini modelleri başarısız oldu: {last_gemini_exc}")
    required_fields = [
        "gundem_konusu",
        "kart_baslik",
        "daire_ve_karar_no",
        "instagram_caption",
        "blog_baslik",
        "blog_html",
    ]
    for field in required_fields:
        if not data.get(field):
            raise RuntimeError(f"Gemini JSON çıktısında eksik alan: {field}")

    data["kart_baslik"] = fix_turkish_title(data["kart_baslik"])
    data["blog_baslik"] = fix_turkish_title(data["blog_baslik"])
    data.setdefault("kaynak_url", "https://karararama.yargitay.gov.tr")
    clean_blog_kat = sanitize_category(data.get("blog_kategori", ""), fallback="")
    clean_kat = sanitize_category(data.get("kategori", ""), fallback="")
    data["kategori"] = clean_kat or clean_blog_kat or "Hukuk"
    data["blog_kategori"] = clean_blog_kat or data["kategori"]
    data["gorsel_tema"] = sanitize_theme(data.get("gorsel_tema", ""), data["kategori"])
    data["gorsel_prompt"] = str(data.get("gorsel_prompt") or "luxury dark legal desk leather book warm lamp").strip()
    data["vurgu_kelime"] = str(data.get("vurgu_kelime") or "").strip()

    fallback_ozet = str(data.get("kart_ozet") or data.get("sahne_3_kural") or "").strip()
    fallback_sonuc = str(data.get("pratik_sonuc") or data.get("sahne_4_istisna") or fallback_ozet[:170]).strip()
    data["kart_ozet"] = fallback_ozet or "Yargıtay yerleşik içtihadına göre somut olayın şartları birlikte değerlendirilir."
    data["pratik_sonuc"] = fallback_sonuc or data["kart_ozet"][:170]

    data["sahne_2_yanilgi"] = str(data.get("sahne_2_yanilgi") or data["kart_ozet"][:110]).strip()
    data["sahne_3_kural"] = str(data.get("sahne_3_kural") or data["kart_ozet"][:120]).strip()
    data["sahne_4_istisna"] = str(data.get("sahne_4_istisna") or data["pratik_sonuc"][:120]).strip()

    data.setdefault("blog_ozet", data["kart_ozet"][:220])
    data.setdefault("x_tweet_1", f"{data['kart_baslik']}\n\n{data['sahne_3_kural']}"[:265])
    data.setdefault("x_tweet_2", data["sahne_4_istisna"][:265])
    return data


def _extract_interaction_media(resp_json: dict, media_type: str) -> tuple[bytes, str]:
    """Interactions API JSON yanıtından son üretilen audio veya image verisini ayıklar."""
    raw_b64 = ""
    mime = ""
    for step in resp_json.get("steps", []):
        if step.get("type") != "model_output":
            continue
        for item in step.get("content", []):
            if item.get("type") == media_type and item.get("data"):
                raw_b64 = item["data"]
                mime = item.get("mime_type", "")
    if not raw_b64:
        top_key = f"output_{media_type}"
        top_obj = resp_json.get(top_key) or {}
        if isinstance(top_obj, dict) and top_obj.get("data"):
            raw_b64 = top_obj["data"]
            mime = top_obj.get("mime_type", "")
    if not raw_b64:
        return b"", ""
    return base64.b64decode(raw_b64), mime


def fetch_contextual_background_data_uri(content: dict) -> str:
    """
    Konuya uygun gerçekçi karanlık sinematik arka plan görseli hazırlar (0 TL):
      1) Gemini Flash Image (anahtar destekliyorsa özel 9:16 sinematik fotoğraf üretir)
      2) Wikimedia Commons API (konu temasına uygun gerçek yüksek çözünürlüklü fotoğraf çeker)
      3) İkisi de olmazsa şablonun yerleşik kategori-renkli sinematik ışık zemini devreye girer
    """
    print("3/8 Konuya uygun sinematik arka plan görseli hazırlanıyor...")
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    scene_desc = content.get("gorsel_prompt", "wooden apartment keys on dark table")
    tema = content.get("gorsel_tema", "kira")

    if api_key:
        img_prompt = (
            f"Dark moody editorial vertical photography symbolizing: {scene_desc}. "
            "Shallow depth of field, warm golden-amber rim light against deep midnight shadows, "
            "realistic DSLR cinema still, strictly NO text, NO letters, NO numbers, NO watermarks, NO human faces."
        )
        for model_name in GEMINI_IMAGE_MODELS:
            try:
                resp = requests.post(
                    "https://generativelanguage.googleapis.com/v1beta/interactions",
                    headers={
                        "x-goog-api-key": api_key,
                        "Content-Type": "application/json",
                        "Api-Revision": "2026-05-20",
                    },
                    json={
                        "model": model_name,
                        "input": img_prompt,
                        "response_format": {
                            "type": "image",
                            "aspect_ratio": "9:16",
                        },
                    },
                    timeout=35,
                )
                if resp.status_code < 400:
                    img_bytes, mime = _extract_interaction_media(resp.json(), "image")
                    if len(img_bytes) > 8000:
                        mime = mime or "image/png"
                        b64 = base64.b64encode(img_bytes).decode("ascii")
                        print(f"  Sinematik AI arka plan üretildi ({model_name}, {len(img_bytes) // 1024} KB).")
                        return f"data:{mime};base64,{b64}"
            except Exception as exc:
                print(f"  [Bilgi] {model_name} görsel üretimi atlandı: {exc}")

    # 2. Katman: Wikimedia Commons gerçek fotoğraf araması (0 TL, API anahtarsız)
    query = WIKIMEDIA_THEME_QUERIES.get(tema, "courthouse architecture columns")
    try:
        wm_resp = requests.get(
            "https://commons.wikimedia.org/w/api.php",
            params={
                "action": "query",
                "generator": "search",
                "gsrnamespace": "6",
                "gsrsearch": f"filetype:bitmap {query}",
                "gsrlimit": "8",
                "prop": "imageinfo",
                "iiprop": "url|mime",
                "iiurlwidth": "1080",
                "format": "json",
            },
            headers=WIKIMEDIA_HEADERS,
            timeout=15,
        )
        if wm_resp.status_code == 200:
            pages = list((wm_resp.json().get("query", {}).get("pages") or {}).values())
            candidates = []
            for p in pages:
                info = (p.get("imageinfo") or [{}])[0]
                mime = str(info.get("mime", ""))
                thumb = str(info.get("thumburl") or info.get("url") or "")
                if thumb and ("jpeg" in mime or "png" in mime):
                    candidates.append((thumb, mime))
            if candidates:
                day_idx = datetime.now(timezone.utc).timetuple().tm_yday % len(candidates)
                for offset in range(len(candidates)):
                    chosen_url, chosen_mime = candidates[(day_idx + offset) % len(candidates)]
                    img_r = requests.get(chosen_url, headers=WIKIMEDIA_HEADERS, timeout=15)
                    if img_r.status_code == 200 and len(img_r.content) > 8000:
                        b64 = base64.b64encode(img_r.content).decode("ascii")
                        print(f"  Gerçek fotoğraf arka plan alındı (Wikimedia, tema={tema}, {len(img_r.content) // 1024} KB).")
                        return f"data:{chosen_mime};base64,{b64}"
        else:
            print(f"  [Bilgi] Wikimedia API HTTP {wm_resp.status_code} döndürdü.")
    except Exception as exc:
        print(f"  [Bilgi] Wikimedia fotoğraf araması atlandı (yerleşik sinematik zemin kullanılacak): {exc}")

    print("  Yerleşik kategori-renkli sinematik zemin kullanılıyor.")
    return ""


def _probe_audio_duration(audio_path: Path) -> float:
    result = subprocess.run(
        [
            "ffprobe",
            "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(audio_path),
        ],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"ffprobe süre okuyamadı: {result.stderr[:200]}")
    return max(float(result.stdout.strip()), 0.5)


def _detect_silence_midpoints(audio_path: Path) -> list[float]:
    result = subprocess.run(
        [
            "ffmpeg",
            "-i", str(audio_path),
            "-af", "silencedetect=noise=-30dB:d=0.14",
            "-f", "null",
            "-",
        ],
        capture_output=True,
        text=True,
    )
    starts = [float(x) for x in re.findall(r"silence_start:\s*([0-9.]+)", result.stderr)]
    ends = [float(x) for x in re.findall(r"silence_end:\s*([0-9.]+)", result.stderr)]
    midpoints = []
    for s, e in zip(starts, ends):
        if e > s and s > 0.8:
            midpoints.append((s + e) / 2.0)
    return midpoints


def _compute_4scene_timings_from_single_wav(wav_path: Path, lines: list[str]) -> list[float]:
    total_vo = _probe_audio_duration(wav_path)
    weights = [max(len(line), 18) + 10 for line in lines]
    total_w = float(sum(weights))
    expected_cuts = [
        total_vo * sum(weights[:1]) / total_w,
        total_vo * sum(weights[:2]) / total_w,
        total_vo * sum(weights[:3]) / total_w,
    ]
    midpoints = _detect_silence_midpoints(wav_path)
    used = set()
    cuts = []
    prev = 0.0
    for idx, exp_t in enumerate(expected_cuts):
        best_m = None
        best_dist = 1.15
        for m_i, m_val in enumerate(midpoints):
            if m_i in used:
                continue
            if m_val - prev < 2.1 or (total_vo - m_val) < 1.8:
                continue
            dist = abs(m_val - exp_t)
            if dist < best_dist:
                best_dist = dist
                best_m = (m_i, m_val)
        if best_m is not None:
            used.add(best_m[0])
            chosen = best_m[1]
        else:
            chosen = max(exp_t, prev + 2.2)
        cuts.append(chosen)
        prev = chosen

    d1 = max(cuts[0], 2.4)
    d2 = max(cuts[1] - cuts[0], 2.5)
    d3 = max(cuts[2] - cuts[1], 2.8)
    d4 = max((total_vo - cuts[2]) + 0.65, 2.8)
    return [round(d1, 2), round(d2, 2), round(d3, 2), round(d4, 2)]


async def _synthesize_edge_tts_parts(lines: list[str], out_files: list[Path]) -> None:
    import edge_tts

    for text, fpath in zip(lines, out_files):
        comm = edge_tts.Communicate(text, voice="tr-TR-AhmetNeural", rate="+5%", pitch="-3Hz")
        await comm.save(str(fpath))


def generate_turkish_voiceover(content: dict, voiceover_wav: Path) -> tuple[bool, list[float]]:
    """
    4 sahne metnini kurumsal Türkçe erkek sesiyle seslendirir ve her sahnenin tam süresini döndürür:
      1) Gemini 3.8 TTS (Orus stüdyo sesi, tek akıcı kayıt + sessizlik noktalarından sahne senkronu)
      2) edge-tts tr-TR-AhmetNeural (4 sahne ayrı klip + birebir süre senkronu)
      3) İkisi de başarısız olursa yalnızca fon müziğiyle güvenli varsayılan süreler
    """
    print("4/8 Türkçe seslendirme (TTS) üretiliyor ve sahne süreleri senkronlanıyor...")
    spoken_lines = [
        _prepare_spoken_turkish(content["kart_baslik"]),
        _prepare_spoken_turkish(content["sahne_2_yanilgi"]),
        _prepare_spoken_turkish(content["sahne_3_kural"]),
        _prepare_spoken_turkish(content["sahne_4_istisna"]),
    ]
    voiceover_wav.parent.mkdir(parents=True, exist_ok=True)

    # 1) Birincil: edge-tts tr-TR-AhmetNeural ile sahne bazlı milimetrik senkron veya Gemini 3.8 TTS
    # İlk olarak Gemini 3.8 TTS stüdyo sesini dene
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if api_key:
        transcript = " <short pause> ".join(spoken_lines)
        for tts_model in GEMINI_TTS_MODELS:
            try:
                resp = requests.post(
                    "https://generativelanguage.googleapis.com/v1beta/interactions",
                    headers={
                        "x-goog-api-key": api_key,
                        "Content-Type": "application/json",
                    },
                    json={
                        "model": tts_model,
                        "input": [
                            {
                                "type": "user_input",
                                "content": [
                                    {
                                        "type": "text",
                                        "text": transcript,
                                        "annotations": [
                                            {
                                                "type": "speech_metadata",
                                                "style": "confident, serious, brisk Turkish news anchor, crisp articulation, dynamic engaging pace",
                                            }
                                        ],
                                    }
                                ],
                            }
                        ],
                        "response_format": {"type": "audio"},
                        "generation_config": {
                            "speech_config": [{"voice": "Orus"}],
                        },
                    },
                    timeout=45,
                )
                if resp.status_code < 400:
                    audio_bytes, _ = _extract_interaction_media(resp.json(), "audio")
                    if len(audio_bytes) > 4000:
                        voiceover_wav.write_bytes(audio_bytes)
                        durations = _compute_4scene_timings_from_single_wav(voiceover_wav, spoken_lines)
                        print(f"  Gemini 3.8 TTS seslendirme hazır ({tts_model}, sahne süreleri={durations} sn).")
                        return True, durations
                else:
                    print(f"  [Bilgi] {tts_model} yanıtı HTTP {resp.status_code}, yedek seslendirmeye geçiliyor.")
            except Exception as exc:
                print(f"  [Bilgi] {tts_model} atlandı: {exc}")

    # 2) Yedek: edge-tts (tr-TR-AhmetNeural) — sahne bazlı tam senkron ve 0 TL / API anahtarsız
    try:
        part_files = [voiceover_wav.parent / f"vo-part-{i}-{voiceover_wav.stem}.mp3" for i in range(1, 5)]
        asyncio.run(_synthesize_edge_tts_parts(spoken_lines, part_files))
        part_durs = [_probe_audio_duration(p) for p in part_files]
        pauses = [0.28, 0.28, 0.28, 0.65]
        scene_durations = [round(max(d + p, 2.5), 2) for d, p in zip(part_durs, pauses)]

        # Her parçanın sonuna doğal nefes boşluğu ekleyip tek WAV dosyasında birleştir
        filter_parts = []
        cmd = ["ffmpeg", "-y"]
        for idx, (pf, pad_s) in enumerate(zip(part_files, pauses)):
            cmd.extend(["-i", str(pf)])
            filter_parts.append(
                f"[{idx}:a]aresample=44100,aformat=sample_fmts=fltp:channel_layouts=stereo,apad=pad_dur={pad_s}[a{idx}]"
            )
        concat_in = "".join(f"[a{i}]" for i in range(4))
        filter_complex = ";".join(filter_parts) + f";{concat_in}concat=n=4:v=0:a=1[aout]"
        cmd.extend(["-filter_complex", filter_complex, "-map", "[aout]", str(voiceover_wav)])
        res = subprocess.run(cmd, capture_output=True, text=True)
        for pf in part_files:
            pf.unlink(missing_ok=True)
        if res.returncode == 0 and voiceover_wav.exists():
            print(f"  Türkçe Neural TTS (AhmetNeural) seslendirme hazır (sahne süreleri={scene_durations} sn).")
            return True, scene_durations
    except Exception as exc:
        print(f"  [Uyarı] edge-tts seslendirme de başarısız oldu (yalnızca fon müziğiyle devam edilecek): {exc}")

    return False, [3.2, 3.8, 4.2, 4.0]


def render_media_frames(
    content: dict,
    bg_data_uri: str,
    card_png: Path,
    blog_cover_png: Path,
    scene_pngs: list[Path],
) -> None:
    """Telegram kartı (1080x1350), Web 16:9 kapağı (1200x675) ve 4 sahneli 2K Retina Reels karelerini üretir."""
    print("5/8 Telegram kartı, 16:9 Web kapağı ve 4 sahneli sinematik Reels kareleri üretiliyor (Playwright)...")
    sayfa_adi = os.getenv("IG_HANDLE", DEFAULT_IG_HANDLE).strip() or DEFAULT_IG_HANDLE

    card_html = render_card_html(
        kart_baslik=content["kart_baslik"],
        daire_ve_karar_no=content["daire_ve_karar_no"],
        kart_ozet=content["kart_ozet"],
        pratik_sonuc=content["pratik_sonuc"],
        kategori=content["kategori"],
        sayfa_adi=sayfa_adi,
    )
    blog_cover_html = render_blog_cover_html(
        blog_baslik=content["blog_baslik"],
        daire_ve_karar_no=content["daire_ve_karar_no"],
        kategori=content["kategori"],
    )

    scene_texts = [
        content["kart_baslik"],
        content["sahne_2_yanilgi"],
        content["sahne_3_kural"],
        content["sahne_4_istisna"],
    ]
    scene_htmls = [
        render_reels_scene_html(
            scene_index=idx,
            kart_baslik=content["kart_baslik"],
            vurgu_kelime=content.get("vurgu_kelime", ""),
            daire_ve_karar_no=content["daire_ve_karar_no"],
            sahne_metni=txt,
            kategori=content["kategori"],
            sayfa_adi=sayfa_adi,
            bg_data_uri=bg_data_uri,
            gorsel_tema=content.get("gorsel_tema", "kira"),
        )
        for idx, txt in enumerate(scene_texts, start=1)
    ]

    card_png.parent.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()

        page_card = browser.new_page(viewport={"width": 1080, "height": 1350}, device_scale_factor=1)
        page_card.set_content(card_html, wait_until="load")
        page_card.screenshot(path=str(card_png), full_page=False)
        page_card.close()

        page_blog = browser.new_page(viewport={"width": 1200, "height": 675}, device_scale_factor=1)
        page_blog.set_content(blog_cover_html, wait_until="load")
        page_blog.screenshot(path=str(blog_cover_png), full_page=False)
        page_blog.close()

        # 2x Retina (2160x3840) render: FFmpeg zoompan hareketinde sıfır titreme ve maksimum netlik sağlar
        page_reels = browser.new_page(viewport={"width": 1080, "height": 1920}, device_scale_factor=2)
        for s_html, s_png in zip(scene_htmls, scene_pngs):
            page_reels.set_content(s_html, wait_until="load")
            page_reels.screenshot(path=str(s_png), full_page=False)
        page_reels.close()

        browser.close()


def render_reels_mp4(
    scene_pngs: list[Path],
    scene_durations: list[float],
    has_voiceover: bool,
    voiceover_wav: Path,
    mp4_path: Path,
) -> None:
    """4 sahneli sinematik Ken Burns zoom + yumuşak geçiş + Türkçe seslendirme + kısık fon müzikli 1080x1920 Reels üretir."""
    total_duration = round(sum(scene_durations), 2)
    print(f"6/8 4 sahneli sinematik Reels videosu üretiliyor (FFmpeg, toplam {total_duration:.1f} sn, seslendirme={has_voiceover})...")
    if not AUDIO_FILE.exists():
        raise RuntimeError(f"Fon müziği dosyası bulunamadı: {AUDIO_FILE}")

    mp4_path.parent.mkdir(parents=True, exist_ok=True)
    fade = SCENE_XFADE_SECONDS
    # xfade sonrası her sahnenin tam kendi süresinde kalması için ilk 3 sahneye fade süresi eklenir
    stream_lengths = [
        scene_durations[0] + fade,
        scene_durations[1] + fade,
        scene_durations[2] + fade,
        scene_durations[3],
    ]
    frame_counts = [max(int(math.ceil(length * 30)), 60) for length in stream_lengths]
    off1 = round(scene_durations[0], 3)
    off2 = round(scene_durations[0] + scene_durations[1], 3)
    off3 = round(scene_durations[0] + scene_durations[1] + scene_durations[2], 3)

    zoom_exprs = [
        "min(zoom+0.0007,1.08)",
        "if(lte(on,1),1.07,max(1.00,zoom-0.0006))",
        "min(zoom+0.0006,1.08)",
        "if(lte(on,1),1.07,max(1.00,zoom-0.0005))",
    ]
    v_filters = []
    for i, (fc, z_expr) in enumerate(zip(frame_counts, zoom_exprs)):
        v_filters.append(
            f"[{i}:v]zoompan=z='{z_expr}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
            f"d={fc}:s=1080x1920:fps=30,format=yuv420p,setsar=1[v{i}]"
        )

    v_chain = (
        ";".join(v_filters)
        + f";[v0][v1]xfade=transition=fade:duration={fade}:offset={off1}[v01]"
        + f";[v01][v2]xfade=transition=fade:duration={fade}:offset={off2}[v012]"
        + f";[v012][v3]xfade=transition=fade:duration={fade}:offset={off3}[vmain]"
        + f";color=c=#d4af37:s=1080x8:r=30:d={total_duration}[bar]"
        + f";[vmain][bar]overlay=x='-W+(W*t/{total_duration})':y=0:shortest=1,format=yuv420p[vout]"
    )

    cmd = ["ffmpeg", "-y"]
    for s_png in scene_pngs:
        cmd.extend(["-i", str(s_png)])

    fade_out_start = round(max(total_duration - 0.85, 0.5), 2)
    if has_voiceover and voiceover_wav.exists():
        cmd.extend(["-i", str(voiceover_wav)])
        cmd.extend(["-stream_loop", "-1", "-i", str(AUDIO_FILE)])
        a_chain = (
            f";[4:a]aresample=44100,aformat=sample_fmts=fltp:channel_layouts=stereo,"
            f"volume=1.30,apad=pad_dur=2.0,atrim=0:{total_duration},asetpts=PTS-STARTPTS[vo]"
            f";[5:a]aresample=44100,aformat=sample_fmts=fltp:channel_layouts=stereo,"
            f"volume=0.13,atrim=0:{total_duration},afade=t=out:st={fade_out_start}:d=0.8,asetpts=PTS-STARTPTS[bgm]"
            f";[vo][bgm]amix=inputs=2:duration=first:dropout_transition=0:normalize=0,alimiter=limit=0.95[aout]"
        )
    else:
        cmd.extend(["-stream_loop", "-1", "-i", str(AUDIO_FILE)])
        a_chain = (
            f";[4:a]aresample=44100,aformat=sample_fmts=fltp:channel_layouts=stereo,"
            f"volume=0.85,atrim=0:{total_duration},afade=t=out:st={fade_out_start}:d=0.8,asetpts=PTS-STARTPTS[aout]"
        )

    cmd.extend(
        [
            "-filter_complex", v_chain + a_chain,
            "-map", "[vout]",
            "-map", "[aout]",
            "-t", str(total_duration),
            "-c:v", "libx264",
            "-preset", "medium",
            "-crf", "21",
            "-r", "30",
            "-c:a", "aac",
            "-b:a", "160k",
            "-ar", "44100",
            "-movflags", "+faststart",
            str(mp4_path),
        ]
    )
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"FFmpeg hata verdi: {result.stderr[-700:]}")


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


def send_telegram_x_draft(content: dict, blog_url: str) -> None:
    """X (Twitter) için tek dokunuşla kopyalanabilir 3'lü flood taslağını Telegram'a gönderir."""
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        return

    t1 = str(content.get("x_tweet_1", "")).strip()[:275]
    t2 = str(content.get("x_tweet_2", "")).strip()[:275]
    link_satiri = blog_url or "https://gulavukatlik.com/makaleler/"
    t3 = (
        f"Konunun mevzuat dayanakları ve sıkça sorulan sorular:\n{link_satiri}\n\n"
        "Genel hukuki bilgilendirme amaçlıdır; hukuki mütalaa niteliği taşımaz."
    )

    msg_html = (
        "<b>🐦 X (Twitter) İçin Hazır 3'lü Flood</b>\n"
        "<i>(Her kutuya tek dokunuşla kopyalayıp sırayla paylaşabilirsin)</i>\n\n"
        f"<b>1️⃣ Ana Tweet (Linksiz — yüksek erişim):</b>\n<pre>{html.escape(t1)}</pre>\n\n"
        f"<b>2️⃣ Yanıt 1 (Yargıtay kuralı):</b>\n<pre>{html.escape(t2)}</pre>\n\n"
        f"<b>3️⃣ Yanıt 2 (Makale linki):</b>\n<pre>{html.escape(t3)}</pre>"
    )

    try:
        http_request_with_retry(
            "POST",
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={
                "chat_id": chat_id,
                "text": msg_html,
                "parse_mode": "HTML",
                "disable_web_page_preview": True,
            },
            timeout=30,
        )
        print("Telegram'a hazır X (Twitter) 3'lü flood taslağı gönderildi.")
    except Exception as exc:
        print(f"[Uyarı] Telegram X taslağı gönderilemedi (akış devam ediyor): {exc}")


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
    print("8/8 Instagram Reels taslağı oluşturuluyor ve yayınlanıyor...")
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


def publish_facebook_reel(video_url: str, caption: str, blog_url: str) -> str:
    """Facebook Sayfasına (OFG Hukuk Danışmanlık) Reels yayınlar (Keşfet + 35+ kitle için)."""
    page_id = os.getenv("FACEBOOK_PAGE_ID", "").strip()
    page_token = os.getenv("FACEBOOK_PAGE_ACCESS_TOKEN", "").strip()
    if not page_id or not page_token:
        print("Facebook Page bilgileri tanımlı değil, Facebook Reels atlandı.")
        return ""

    print("Facebook Reels yayınlanıyor (Keşfet + Sayfa)...")
    fb_description = caption
    if blog_url:
        fb_description = f"{caption}\n\n📄 Detaylı makale: {blog_url}"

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
                "description": fb_description[:2000],
                "access_token": page_token,
            },
            timeout=30,
        )
        print(f"Facebook Reels yayınlandı. Video ID: {video_id}")
        return str(video_id)
    except Exception as exc:
        print(f"[Uyarı] Facebook Reels yayınlanamadı (diğer kanallar etkilenmedi): {exc}")
        send_telegram_error(f"Facebook Reels uyarısı (Instagram ve Web yayınlandı): {exc}")
        return ""


def publish_blog_article(content: dict, image_url: str) -> str:
    print("Web sitesinde makale yayınlanıyor (gulavukatlik.com)...")
    api_url = os.getenv("BLOG_API_URL", DEFAULT_BLOG_API_URL).strip() or DEFAULT_BLOG_API_URL
    api_key = os.getenv("BLOG_API_KEY", "").strip()
    if not api_key:
        print("[Uyarı] BLOG_API_KEY tanımlı değil, web makalesi atlandı.")
        return ""

    payload = {
        "title": content["blog_baslik"],
        "summary": content["blog_ozet"],
        "content_html": content["blog_html"],
        "category": content["blog_kategori"],
        "image_url": image_url,
        "author": os.getenv("BLOG_AUTHOR", "omer").strip() or "omer",
    }
    try:
        resp = http_request_with_retry(
            "POST",
            api_url,
            headers={
                "X-API-KEY": api_key,
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": RSS_HEADERS["User-Agent"],
            },
            json=payload,
            timeout=30,
        )
        raw_body = (resp.text or "").strip()
        if not raw_body:
            raise RuntimeError(
                f"Web API boş yanıt döndürdü (HTTP {resp.status_code}, Content-Type: {resp.headers.get('content-type', '-')})"
            )
        try:
            resp_json = resp.json()
        except ValueError as json_exc:
            raise RuntimeError(
                f"Web API geçerli JSON döndürmedi (HTTP {resp.status_code}, Content-Type: {resp.headers.get('content-type', '-')}): {raw_body[:250]}"
            ) from json_exc

        blog_url = str(resp_json.get("url", "")).strip()
        print(f"Web makalesi yayınlandı: {blog_url}")
        return blog_url
    except Exception as exc:
        print(f"[Uyarı] Web makalesi yayınlanamadı (Instagram ve diğer kanallar etkilenmedi): {exc}")
        send_telegram_error(f"Web makalesi uyarısı (Instagram yayınlandı, çift paylaşım engellendi): {exc}")
        return ""


def main() -> None:
    dry_run = os.getenv("DRY_RUN", "false").strip().lower() == "true"
    force_run = os.getenv("FORCE_RUN", "false").strip().lower() == "true"
    today_slug = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    card_png = OUTPUT_DIR / f"card-{today_slug}.png"
    blog_cover_png = OUTPUT_DIR / f"blog-cover-{today_slug}.png"
    scene_pngs = [OUTPUT_DIR / f"scene-{i}-{today_slug}.png" for i in range(1, 5)]
    voiceover_wav = OUTPUT_DIR / f"voiceover-{today_slug}.wav"
    mp4_path = OUTPUT_DIR / f"reels-{today_slug}.mp4"

    published = load_published_topics()
    if not dry_run and not force_run:
        if already_published_today(published):
            print("Bugün (TR tarihiyle) arşivde zaten yayın kaydı var. Çift paylaşımı önlemek için atlandı.")
            return
        ig_already, ig_existing_id = already_published_on_instagram_today()
        if ig_already:
            print(
                f"Bugün (TR tarihiyle) Instagram hesabında zaten bot paylaşımı var (Media ID: {ig_existing_id}). "
                "Çift paylaşımı önlemek için atlandı."
            )
            return

    recent_topics = [
        f"{row['topic']} ({row['cardTitle']})" if row.get("cardTitle") else row["topic"]
        for row in published
        if row.get("topic")
    ]

    basliklar = fetch_rss_headlines(recent_topics, limit=24)
    content = generate_legal_content(basliklar, recent_topics)
    blog_words = len(re.sub(r"<[^>]+>", " ", content["blog_html"]).split())
    print(f"Seçilen konu: {content['gundem_konusu']} | Kategori: {content['kategori']} | Tema: {content['gorsel_tema']}")
    print(f"Sahne 1 (Kanca): {content['kart_baslik']} [Vurgu: {content['vurgu_kelime']}]")
    print(f"Sahne 2 (Yanılgı): {content['sahne_2_yanilgi']}")
    print(f"Sahne 3 (Kural): {content['sahne_3_kural']}")
    print(f"Sahne 4 (İstisna): {content['sahne_4_istisna']}")
    print(f"Web makale başlığı: {content['blog_baslik']} ({blog_words} kelime)")

    bg_data_uri = fetch_contextual_background_data_uri(content)
    has_voiceover, scene_durations = generate_turkish_voiceover(content, voiceover_wav)
    render_media_frames(content, bg_data_uri, card_png, blog_cover_png, scene_pngs)
    render_reels_mp4(scene_pngs, scene_durations, has_voiceover, voiceover_wav, mp4_path)

    if dry_run:
        (OUTPUT_DIR / f"blog-{today_slug}.html").write_text(content["blog_html"], encoding="utf-8")
        print("DRY_RUN=true olduğu için Cloudinary / Telegram / Instagram / Web adımları atlandı.")
        print(f"Üretilen dosyalar: {card_png}, {blog_cover_png}, {scene_pngs}, {mp4_path}")
        return

    print("7/8 Görseller ve video Cloudinary'ye yükleniyor...")
    blog_image_url = upload_to_cloudinary(blog_cover_png, "image", "hukuk-bot/blog-covers", f"blog-{today_slug}")
    video_url = upload_to_cloudinary(mp4_path, "video", "hukuk-bot/reels", f"reels-{today_slug}")
    print(f"Cloudinary web kapağı (16:9): {blog_image_url}")
    print(f"Cloudinary Reels video: {video_url}")

    send_telegram_preview(card_png, content)
    instagram_media_id = publish_instagram_reels(video_url, content["instagram_caption"])
    blog_url = ""
    facebook_reel_id = ""
    try:
        blog_url = publish_blog_article(content, blog_image_url)
        facebook_reel_id = publish_facebook_reel(video_url, content["instagram_caption"], blog_url)
        send_telegram_x_draft(content, blog_url)
    finally:
        save_published_topic(
            {
                "date": datetime.now(timezone.utc).isoformat(),
                "topic": content["gundem_konusu"],
                "cardTitle": content["kart_baslik"],
                "blogTitle": content["blog_baslik"],
                "blogUrl": blog_url,
                "instagramMediaId": instagram_media_id,
                "facebookReelId": facebook_reel_id,
                "imageUrl": blog_image_url,
            }
        )
    print("Tüm adımlar tamamlandı ve konu arşive kaydedildi.")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"KRİTİK HATA: {exc}", file=sys.stderr)
        if os.getenv("DRY_RUN", "false").strip().lower() != "true":
            send_telegram_error(str(exc))
        sys.exit(1)
