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

RSS_HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "application/rss+xml, application/xml, text/xml, */*",
}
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


REQUIRED_CONTENT_FIELDS = [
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
    "kaynak_url",
    "kart_ozet",
    "pratik_sonuc",
    "instagram_caption",
    "blog_baslik",
    "blog_kategori",
    "blog_ozet",
    "blog_html",
    "x_tweet_1",
    "x_tweet_2",
]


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
    if content["gorsel_tema"] not in WIKIMEDIA_THEME_QUERIES:
        raise RuntimeError(f"Geçersiz gorsel_tema: {content['gorsel_tema']}")

    if not dry_run:
        tr_today = datetime.now(timezone(timedelta(hours=3))).date().isoformat()
        if content.get("yayin_tarihi") != tr_today:
            raise RuntimeError(f"İçerik bugünün ({tr_today}) onaylı içeriği değil: {content.get('yayin_tarihi')}")
        new_title = _tr_lower(content["kart_baslik"]).strip(" ?.!")
        if any(_tr_lower(row.get("cardTitle", "")).strip(" ?.!") == new_title for row in published):
            raise RuntimeError(f"Bu başlık daha önce paylaşılmış: {content['kart_baslik']}")
    return content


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

    content = load_approved_content(published, dry_run)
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
