from __future__ import annotations

import hashlib
import html
import json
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
    render_reels_detail_html,
    render_reels_hook_html,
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
    "gemini-3.1-flash-lite",
    "gemini-2.5-flash-lite",
]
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
    # Son 100 kaydı tut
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
    # "Hangi ... mi?" / "Nasıl ... mı?" gibi çift soru eki hatalarını temizle
    has_question_word = bool(
        re.search(
            r"\b(hangi|nasıl|nelerdir|nedir|neden|niçin|kaç|kimler|nerede|ne zaman|ne yapılır|ne olur|ne kadar)\b",
            _tr_lower(fixed),
        )
    )
    if has_question_word:
        fixed = re.sub(r"\s+(mı|mi|mu|mü)\s*\?$", "?", fixed)
    # Soru kelimesi veya soru eki içeren başlıkta soru işareti unutulduysa ekle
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
    print("1/7 Tüm haber kaynakları + X Türkiye gündemi ortak havuzda toplanıyor...")
    entries = []  # (title, source_name, keywords)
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

    # Son 14 paylaşımdaki konu anahtar kelimeleriyle çakışan başlıkları önceden ele
    recent_kw_sets = [_extract_keywords(t) for t in recent_topics[:14]]
    recent_kw_sets = [kws for kws in recent_kw_sets if kws]

    scored = []
    skipped_count = 0
    for idx, (title_text, source_name, kws) in enumerate(entries):
        if any(len(kws & past_kws) >= 2 for past_kws in recent_kw_sets):
            skipped_count += 1
            continue

        # Kaç FARKLI haber kaynağında ortak geçtiğini hesapla
        matching_sources = {source_name}
        if kws:
            for other_title, other_source, other_kws in entries:
                if other_source != source_name and len(kws & other_kws) >= 2:
                    matching_sources.add(other_source)

        in_x_trend = bool(kws and (kws & x_trend_kws))
        consensus_score = len(matching_sources) * 2 + (2 if in_x_trend else 0)
        scored.append((consensus_score, -idx, title_text, source_name, len(matching_sources), in_x_trend))

    if skipped_count:
        print(f"  Arşivle çakışan {skipped_count} haber başlığı otomatik elendi.")

    if len(scored) < 5:
        scored = [(2, -i, t, s, 1, False) for i, (t, s, _) in enumerate(entries[:limit])]

    # En çok kaynakta ortak geçen + X gündemiyle kesişen konuları en üste çıkar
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
    print("2/7 Gemini ile gündem + Yargıtay içtihadı üretiliyor...")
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
        "1) KONU SEÇİMİ (ORTAK GÜNDEM ÖNCELİĞİ): Yukarıdaki çoklu haber havuzunda birden fazla kaynakta ortak geçen "
        "('[2+ kaynakta ortak]' / '[X gündeminde]' etiketli) VE/VEYA X Türkiye gündeminde de konuşulan konulardan, "
        "siyasi polemik, bot/kampanya etiketi, dış politika, spor ve magazin hariç doğrudan sıradan vatandaşın günlük "
        "hayatına, cebine, işine, evine, aracına veya ailesine dokunan en güçlü 1 hukuki konuyu seç "
        "(öncelik sırası: iş hukuku, kira, tüketici, trafik/sigorta, bilişim/dolandırıcılık, aile/miras, bireysel ceza hukuku). "
        "Daha önce paylaşılan konu ve temalardan farklı olsun.\n"
        "2) YARGITAY İÇTİHADI VE DOĞRU TERMİNOLOJİ: Bu konuyla doğrudan ilgili bilinen, gerçek bir Yargıtay "
        "yerleşik içtihadını/ilkesini seç. Emin olmadığın Esas/Karar numarasını asla uydurma; sadece ilgili "
        "Yargıtay Dairesini ve yerleşik ilkeyi yaz. Türk hukuk terminolojisini ve hukuki şartları/istisnaları "
        "hatasız kullan (ör. 'dolaylı kast' değil 'olası kast'; soru başlığı ile karar özeti birebir örtüşsün).\n"
        "3) TBB REKLAM YASAĞI YÖNETMELİĞİ (SIFIR TAVİZ):\n"
        "- Bu paylaşım Av. Ömer Faruk Gül'ün kurumsal sayfasından YALNIZCA kamuyu genel hukuki bilgilendirme amacıyla yapılır.\n"
        "- ASLA reklam, iş temini, müvekkil çekme, övünme veya yönlendirme cümlesi kullanma.\n"
        "- KESİNLİKLE YASAK İFADELER: 'avukatımdan', 'bir avukata danışın', 'hukuki destek alın', "
        "'profesyonel hukuki danışmanlık alınması tavsiye edilir', 'bize ulaşın', 'DM atın', 'iletişime geçin', "
        "'randevu alın', 'büromuz', 'ofisimiz', 'hizmetlerimiz', 'uzman ekibimiz', 'en iyi', 'kesin kazanırsınız', "
        "'takip edin', 'kaydetmeyi unutmayın', 'arkadaşını etiketle', 'ŞOK!', 'YANDI!'.\n"
        "- Dil: Sade, ciddi, meslek onuruna yakışır, objektif ve imla hatasız Türkçe.\n"
        "4) SOMUT VE MERAK UYANDIRAN ANLATIM (AI KLİŞESİ YASAK):\n"
        "- 'Hukuki açıdan titizlikle incelenmektedir', 'yasal güvence altındadır', 'önem arz etmektedir', "
        "'esas alınır' gibi içi boş genel geçer kalıplar YASAK.\n"
        "- kart_baslik: Ders başlığı gibi sıkıcı olmasın; avukatlık ciddiyetini koruyan, okuyanın cevabını merak "
        "edeceği doğal Türkçe bir hukuki soru veya net kural olsun (5-9 kelime; 'Hangi/Nasıl/Nedir/Nelerdir' ile "
        "kurulan sorularda asla 'mı/mi/mu/mü' ekleme; tek soru yapısı kur, soru eki kullanılırsa küçük harfle yaz).\n"
        "- kart_ozet: Yargıtay'ın bu konudaki somut kuralını ve hukuki sınırını net anlatan 2 cümle (maks. 230 karakter).\n"
        "- pratik_sonuc: kart_ozet'teki cümleyi TEKRAR ETME! Üstte genel kuralı verdin; burada ise bunun vatandaşa yansıyan somut istisnasını, süresini, ispat şartını veya pratik sonucunu yaz (1-2 cümle, maks. 175 karakter, reklam/yönlendirme yok).\n"
        "5) ŞEHİR / İLÇE AYRIMI VE WEB MAKALESİ KALİTESİ:\n"
        "- Instagram alanlarında (kart_baslik, kart_ozet, pratik_sonuc, instagram_caption ve hashtaglerde) "
        "KESİNLİKLE şehir veya ilçe adı (Kocaeli, Gebze, İzmit, Kartepe vb.) GEÇMESİN.\n"
        "- Web sitesi makalesi (blog_html) 650-850 kelime uzunluğunda, kapsamlı ve öğretici olsun: "
        "3-4 adet net <h2> alt başlık, kesin emin olduğun ilgili kanun maddeleri (ör. 4857 sayılı İş Kanunu, "
        "6098 sayılı TBK, 5237 sayılı TCK, 6502 sayılı TKHK vb. — emin olmadığın madde numarasını uydurma), "
        "hızlı okuma için madde işaretli (<ul><li>) özet ve en altta <h2>Sıkça Sorulan Sorular</h2> altında "
        "2-3 kısa soru-cevap (<h3> ve <p>) içersin.\n"
        "- Yerel SEO (yapay doldurma YASAK): 'Kocaeli' (ve yalnızca doğal oturuyorsa en fazla 1 ilçe, ör. Gebze veya İzmit) "
        "tüm makale boyunca EN FAZLA 1-2 kez, tek bir cümlede 4 ilçeyi art arda saymadan, reklam/iş temini dili olmadan doğal bağlamda geçsin.\n"
        "6) Yanıtını SADECE aşağıdaki geçerli JSON formatında ver, başına veya sonuna başka metin ekleme:\n"
        '{"gundem_konusu":"Seçilen gündem konusu (kısa)",'
        '"kategori":"Kısa hukuk dalı (Örn: İş Hukuku, Kira Hukuku, Ceza Hukuku, Tüketici Hukuku, Aile Hukuku, Trafik Hukuku, Bilişim Hukuku)",'
        '"kart_baslik":"Ciddi, merak uyandıran somut hukuki soru veya ilke başlığı (5-9 kelime, şehir adı yok)",'
        '"daire_ve_karar_no":"Örn: Yargıtay 9. Hukuk Dairesi | Yerleşik İçtihat",'
        '"kart_ozet":"Yargıtay\'ın somut kuralını ve hukuki sınırını anlatan imla hatasız 2 cümle (maks. 230 karakter, AI klişesi ve şehir adı yok)",'
        '"pratik_sonuc":"Vatandaş için kart_ozet\'i tekrar etmeyen 1-2 cümlelik net istisna/süre/ispat/pratik bilgi (maks. 175 karakter, reklam/yönlendirme ve şehir adı yok)",'
        '"instagram_caption":"Okunaklı 3 kısa paragraf (şehir/ilçe adı, reklam ve etkileşim dilenciliği KESİNLİKLE yok): 1) Gündem olayı 2) Yargıtay\'ın somut gerekçesi ve ölçütü 3) Pratik hukuki çerçeve + \'Bu paylaşım genel bilgilendirme amaçlıdır, hukuki mütalaa niteliği taşımaz.\' + 5-7 genel hukuk hashtagi",'
        '"kaynak_url":"https://karararama.yargitay.gov.tr",'
        '"blog_baslik":"SEO uyumlu bilgilendirici makale başlığı (55-72 karakter, soru ekleri küçük harfle)",'
        '"blog_kategori":"Örn: İş Hukuku, Kira Hukuku, Ceza Hukuku, Aile Hukuku, Tüketici Hukuku",'
        '"blog_ozet":"Makale için 2 cümlelik net SEO özeti (maks. 220 karakter)",'
        '"blog_html":"<h2>...</h2><p>...</p><ul><li>...</li></ul><h2>Sıkça Sorulan Sorular</h2><h3>...</h3><p>...</p>... (650-850 kelimelik tam bilgilendirici SEO makalesi, Kocaeli en fazla 1-2 kez doğal bağlamda ve reklamsız geçecek, sonunda yalnızca \'Bu yazı genel hukuki bilgilendirme amaçlıdır; somut olaylara ilişkin hukuki mütalaa niteliği taşımaz.\' notu)",'
        '"x_tweet_1":"X (Twitter) 1. ana tweet (maks. 260 karakter, LİNK YOK, HASHTAG YOK, ŞEHİR ADI YOK): Gündemdeki bu olayı sade, doğal ve akıcı Türkçe ile anlatan, robotik durmayan, TBB Reklam Yasağına tam uyumlu 2-3 cümlelik dikkat çekici hukuki tespit",'
        '"x_tweet_2":"X (Twitter) 2. tweet yanıtı (maks. 260 karakter, LİNK YOK, HASHTAG YOK, ŞEHİR ADI YOK): Yargıtay\'ın bu konudaki somut kuralı ve herkesin bilmediği pratik istisna/sınır (sade, doğal dil, reklam/yönlendirme yok)"}'
    )

    payload = {
        "generationConfig": {
            "responseMimeType": "application/json",
            "maxOutputTokens": 4096,
        },
        "contents": [{"parts": [{"text": prompt}]}],
    }
    resp = None
    last_gemini_exc = None
    for model_name in candidate_models:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent"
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
            if model_name != primary_model:
                print(f"  [Bilgi] Yedek Gemini modeliyle içerik üretildi: {model_name}")
            break
        except Exception as exc:
            last_gemini_exc = exc
            print(f"  [Uyarı] Gemini modeli ({model_name}) başarısız, sonraki yedek modele geçiliyor: {exc}")
    if resp is None:
        raise RuntimeError(f"Tüm Gemini modelleri başarısız oldu: {last_gemini_exc}")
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

    data["kart_baslik"] = fix_turkish_title(data["kart_baslik"])
    data["blog_baslik"] = fix_turkish_title(data["blog_baslik"])
    data.setdefault("kaynak_url", "https://karararama.yargitay.gov.tr")
    clean_blog_kat = sanitize_category(data.get("blog_kategori", ""), fallback="")
    clean_kat = sanitize_category(data.get("kategori", ""), fallback="")
    data["kategori"] = clean_kat or clean_blog_kat or "Hukuk"
    data["blog_kategori"] = clean_blog_kat or data["kategori"]
    data.setdefault("pratik_sonuc", data["kart_ozet"][:175])
    data.setdefault("blog_ozet", data["kart_ozet"][:220])
    data.setdefault("x_tweet_1", f"{data['kart_baslik']}\n\n{data['kart_ozet']}"[:265])
    data.setdefault("x_tweet_2", data["pratik_sonuc"][:265])
    return data


def render_media_frames(
    content: dict,
    card_png: Path,
    blog_cover_png: Path,
    hook_png: Path,
    detail_png: Path,
) -> None:
    """Telegram kartı (1080x1350), Web 16:9 kapağı (1200x675) ve 2 sahneli Reels karelerini (1080x1920) üretir."""
    print("3/7 Telegram kartı, 16:9 Web kapağı ve 2 sahneli Reels kareleri üretiliyor (Playwright)...")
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
    hook_html = render_reels_hook_html(
        kart_baslik=content["kart_baslik"],
        kategori=content["kategori"],
        sayfa_adi=sayfa_adi,
    )
    detail_html = render_reels_detail_html(
        kart_baslik=content["kart_baslik"],
        daire_ve_karar_no=content["daire_ve_karar_no"],
        kart_ozet=content["kart_ozet"],
        pratik_sonuc=content["pratik_sonuc"],
        kategori=content["kategori"],
        sayfa_adi=sayfa_adi,
    )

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

        page_reels = browser.new_page(viewport={"width": 1080, "height": 1920}, device_scale_factor=1)
        page_reels.set_content(hook_html, wait_until="load")
        page_reels.screenshot(path=str(hook_png), full_page=False)

        page_reels.set_content(detail_html, wait_until="load")
        page_reels.screenshot(path=str(detail_png), full_page=False)
        page_reels.close()

        browser.close()


def render_reels_mp4(hook_png: Path, detail_png: Path, mp4_path: Path) -> None:
    """2 sahneli (kanca -> yumuşak geçiş -> karar kartı) + altın süre çubuklu 1080x1920 Reels üretir."""
    print("4/7 2 sahneli 1080x1920 dinamik Reels videosu üretiliyor (FFmpeg)...")
    if not AUDIO_FILE.exists():
        raise RuntimeError(f"Fon müziği dosyası bulunamadı: {AUDIO_FILE}")

    mp4_path.parent.mkdir(parents=True, exist_ok=True)
    filter_complex = (
        "[0:v]scale=1080:1920,format=yuv420p,setsar=1[v0];"
        "[1:v]scale=1080:1920,format=yuv420p,setsar=1[v1];"
        "[v0][v1]xfade=transition=fade:duration=0.45:offset=2.2[main];"
        f"color=c=#d4af37:s=1080x8:r=30:d={REELS_DURATION_SECONDS}[bar];"
        f"[main][bar]overlay=x='-W+(W*t/{REELS_DURATION_SECONDS})':y=0:shortest=1,format=yuv420p[v]"
    )
    cmd = [
        "ffmpeg",
        "-y",
        "-loop", "1", "-t", "2.65", "-framerate", "30", "-i", str(hook_png),
        "-loop", "1", "-t", "9.8", "-framerate", "30", "-i", str(detail_png),
        "-i", str(AUDIO_FILE),
        "-filter_complex", filter_complex,
        "-map", "[v]",
        "-map", "2:a",
        "-t", str(REELS_DURATION_SECONDS),
        "-c:v", "libx264",
        "-preset", "medium",
        "-crf", "22",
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


def publish_facebook_reel(video_url: str, caption: str, blog_url: str) -> str:
    """Facebook Sayfasına (OFG Hukuk Danışmanlık) Reels yayınlar (Keşfet + 35+ kitle için)."""
    page_id = os.getenv("FACEBOOK_PAGE_ID", "").strip()
    page_token = os.getenv("FACEBOOK_PAGE_ACCESS_TOKEN", "").strip()
    if not page_id or not page_token:
        print("Facebook Page bilgileri tanımlı değil, Facebook Reels atlandı.")
        return ""

    print("8/8 Facebook Reels yayınlanıyor (Keşfet + Sayfa)...")
    fb_description = caption
    if blog_url:
        fb_description = f"{caption}\n\n📄 Detaylı makale: {blog_url}"

    try:
        # 1) Upload oturumunu başlat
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

        # 2) Cloudinary MP4 URL'ini Meta sunucusuna aktar
        http_request_with_retry(
            "POST",
            upload_url,
            headers={"Authorization": f"OAuth {page_token}", "file_url": video_url},
            timeout=60,
        )

        # 3) Reels'i yayına al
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
    print("7/7 Web sitesinde makale yayınlanıyor (gulavukatlik.com)...")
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
    hook_png = OUTPUT_DIR / f"hook-{today_slug}.png"
    detail_png = OUTPUT_DIR / f"detail-{today_slug}.png"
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
    print(f"Seçilen konu: {content['gundem_konusu']} | Kategori: {content['kategori']}")
    print(f"Kart başlığı: {content['kart_baslik']}")
    print(f"Pratik sonuç: {content['pratik_sonuc']}")
    print(f"Web makale başlığı: {content['blog_baslik']} ({blog_words} kelime)")

    render_media_frames(content, card_png, blog_cover_png, hook_png, detail_png)
    render_reels_mp4(hook_png, detail_png, mp4_path)

    if dry_run:
        # Test incelemesi için üretilen makale HTML'ini de kaydet
        (OUTPUT_DIR / f"blog-{today_slug}.html").write_text(content["blog_html"], encoding="utf-8")
        print("DRY_RUN=true olduğu için Cloudinary / Telegram / Instagram / Web adımları atlandı.")
        print(f"Üretilen dosyalar: {card_png}, {blog_cover_png}, {hook_png}, {detail_png}, {mp4_path}")
        return

    print("5/7 Görseller ve video Cloudinary'ye yükleniyor...")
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
