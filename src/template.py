from __future__ import annotations

import html
import re


def _tr_upper(text: str) -> str:
    """Türkçe karakter kurallarına uygun büyük harfe çevirir."""
    return (
        str(text)
        .replace("i", "İ")
        .replace("ı", "I")
        .replace("ğ", "Ğ")
        .replace("ü", "Ü")
        .replace("ş", "Ş")
        .replace("ö", "Ö")
        .replace("ç", "Ç")
        .upper()
    )


def _highlight_phrase_html(text: str, phrase: str) -> str:
    """Başlık içindeki vurgu kelimesini Türkçe büyük/küçük harf duyarlı şekilde altın renkle işaretler."""
    raw_text = str(text or "").strip()
    raw_phrase = str(phrase or "").strip()
    if not raw_phrase:
        return html.escape(raw_text)

    idx = _tr_upper(raw_text).find(_tr_upper(raw_phrase))
    if idx < 0:
        return html.escape(raw_text)

    end = idx + len(raw_phrase)
    before = html.escape(raw_text[:idx])
    target = html.escape(raw_text[idx:end])
    after = html.escape(raw_text[end:])
    return f'{before}<span class="hl">{target}</span>{after}'


_WATERMARK_SVG = """
<svg class="watermark" viewBox="0 0 240 240" fill="none" xmlns="http://www.w3.org/2000/svg">
  <g stroke="#d4af37" stroke-width="3" stroke-linecap="round" stroke-linejoin="round">
    <line x1="120" y1="32" x2="120" y2="200"/>
    <line x1="76" y1="200" x2="164" y2="200"/>
    <line x1="92" y1="212" x2="148" y2="212"/>
    <line x1="48" y1="68" x2="192" y2="68"/>
    <circle cx="120" cy="44" r="8"/>
    <path d="M48 68 L28 124 L68 124 Z"/>
    <path d="M24 124 C24 140 72 140 72 124"/>
    <path d="M192 68 L172 124 L212 124 Z"/>
    <path d="M168 124 C168 140 216 140 216 124"/>
  </g>
</svg>
"""

_THEME_PALETTES = {
    "kira": ("#1e3a5f", "#0c1829", "#d4af37"),
    "is": ("#1f3652", "#0b1626", "#e0b84c"),
    "bilisim": ("#16384c", "#081624", "#38bdf8"),
    "trafik": ("#2b2d42", "#0d1321", "#f59e0b"),
    "tuketici": ("#1b3b36", "#091918", "#eab308"),
    "aile": ("#38263e", "#120d1d", "#eab308"),
    "miras": ("#33291f", "#120f0c", "#d4af37"),
    "ceza": ("#3b1f2b", "#120910", "#d4af37"),
}


def render_card_html(
    kart_baslik: str,
    daire_ve_karar_no: str,
    kart_ozet: str,
    pratik_sonuc: str,
    kategori: str = "Hukuk",
    sayfa_adi: str = "@avukatomerfarukgul",
) -> str:
    """1080x1350 kurumsal Yargıtay Kararı kartı (Telegram önizleme)."""
    baslik = html.escape(str(kart_baslik))
    daire = html.escape(str(daire_ve_karar_no))
    ozet = html.escape(str(kart_ozet))
    sonuc = html.escape(str(pratik_sonuc))
    kat = html.escape(_tr_upper(kategori or "Hukuk"))
    marka = html.escape(str(sayfa_adi))

    return f"""<!DOCTYPE html>
<html lang="tr">
<head>
<meta charset="UTF-8">
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    width: 1080px;
    height: 1350px;
    position: relative;
    overflow: hidden;
    background: radial-gradient(circle at 85% 15%, #193459 0%, #0d1d36 52%, #07101f 100%);
    color: #f8fafc;
    font-family: 'Liberation Serif', 'DejaVu Serif', Georgia, 'Times New Roman', serif;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    padding: 72px 76px;
  }}
  .watermark {{
    position: absolute;
    right: -40px;
    bottom: 95px;
    width: 440px;
    height: 440px;
    opacity: 0.045;
    pointer-events: none;
  }}
  .header-row {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    position: relative;
    z-index: 2;
  }}
  .top-tag {{
    font-family: 'Liberation Sans', 'DejaVu Sans', Arial, sans-serif;
    font-size: 22px;
    font-weight: 700;
    letter-spacing: 3px;
    color: #d4af37;
    border-bottom: 3px solid #d4af37;
    padding-bottom: 10px;
  }}
  .cat-badge {{
    font-family: 'Liberation Sans', 'DejaVu Sans', Arial, sans-serif;
    font-size: 20px;
    font-weight: 700;
    letter-spacing: 2px;
    color: #f3d77c;
    background: rgba(212, 175, 55, 0.14);
    border: 1.5px solid rgba(212, 175, 55, 0.45);
    padding: 10px 22px;
    border-radius: 999px;
  }}
  .main {{
    position: relative;
    z-index: 2;
    margin-top: 34px;
    margin-bottom: auto;
    display: flex;
    flex-direction: column;
    gap: 32px;
  }}
  h1 {{
    font-size: 56px;
    line-height: 1.18;
    color: #ffffff;
    letter-spacing: -0.5px;
  }}
  .karar-box {{
    background: rgba(212, 175, 55, 0.11);
    border-left: 6px solid #d4af37;
    padding: 22px 30px;
    font-family: 'Liberation Sans', 'DejaVu Sans', Arial, sans-serif;
    font-size: 25px;
    font-weight: 700;
    color: #f3d77c;
  }}
  .ozet {{
    font-family: 'Liberation Sans', 'DejaVu Sans', Arial, sans-serif;
    font-size: 33px;
    line-height: 1.52;
    color: #e2e8f0;
  }}
  .sonuc-box {{
    background: rgba(255, 255, 255, 0.05);
    border: 1.5px solid rgba(212, 175, 55, 0.35);
    border-radius: 14px;
    padding: 28px 32px;
    margin-top: 6px;
  }}
  .sonuc-label {{
    font-family: 'Liberation Sans', 'DejaVu Sans', Arial, sans-serif;
    font-size: 20px;
    font-weight: 700;
    letter-spacing: 2.2px;
    color: #d4af37;
    margin-bottom: 12px;
  }}
  .sonuc-text {{
    font-family: 'Liberation Sans', 'DejaVu Sans', Arial, sans-serif;
    font-size: 29px;
    line-height: 1.48;
    color: #f8fafc;
  }}
  .footer {{
    position: relative;
    z-index: 2;
    display: flex;
    justify-content: space-between;
    align-items: center;
    border-top: 1px solid rgba(255,255,255,0.18);
    padding-top: 24px;
    font-family: 'Liberation Sans', 'DejaVu Sans', Arial, sans-serif;
    font-size: 24px;
    color: #94a3b8;
  }}
  .brand {{
    color: #d4af37;
    font-weight: 700;
  }}
</style>
</head>
<body>
  {_WATERMARK_SVG}
  <div class="header-row">
    <div class="top-tag">GÜNÜN YARGITAY KARARI</div>
    <div class="cat-badge">{kat}</div>
  </div>
  <div class="main">
    <h1>{baslik}</h1>
    <div class="karar-box">{daire}</div>
    <p class="ozet">{ozet}</p>
    <div class="sonuc-box">
      <div class="sonuc-label">KISACA NE ANLAMA GELİYOR?</div>
      <p class="sonuc-text">{sonuc}</p>
    </div>
  </div>
  <div class="footer">
    <span>Detaylar açıklamada • Genel bilgilendirme amaçlıdır</span>
    <span class="brand">{marka}</span>
  </div>
</body>
</html>
"""


def render_reels_scene_html(
    scene_index: int,
    kart_baslik: str,
    vurgu_kelime: str,
    daire_ve_karar_no: str,
    sahne_metni: str,
    kategori: str = "Hukuk",
    sayfa_adi: str = "@avukatomerfarukgul",
    bg_data_uri: str = "",
    gorsel_tema: str = "kira",
) -> str:
    """
    1080x1920 sinematik 4 sahneli Reels karesi üretir:
      1 -> Kanca / Merak Sorusu (aynı zamanda 4:5 profil ızgarasına uyumlu kapak)
      2 -> Sık Düşülen Yanılgı / Somut Durum
      3 -> Yargıtay'ın Net Kuralı
      4 -> Kritik Şart ve İstisna (kaydetme odaklı pratik sonuç)
    """
    kat = html.escape(_tr_upper(kategori or "Hukuk"))
    marka = html.escape(str(sayfa_adi))
    baslik_plain = html.escape(str(kart_baslik))
    baslik_highlighted = _highlight_phrase_html(kart_baslik, vurgu_kelime)
    daire = html.escape(str(daire_ve_karar_no))
    metin = html.escape(str(sahne_metni))

    c1, c2, _ = _THEME_PALETTES.get(str(gorsel_tema).lower().strip(), ("#1b3558", "#0a1526", "#d4af37"))

    bg_img_tag = ""
    if bg_data_uri:
        safe_uri = html.escape(bg_data_uri, quote=True)
        bg_img_tag = f'<img class="bg-photo" src="{safe_uri}" alt="" />'

    dots_html = "".join(
        f'<span class="step-pill {"active" if i == scene_index else ("done" if i < scene_index else "")}"></span>'
        for i in range(1, 5)
    )

    if scene_index == 1:
        center_html = f"""
        <div class="hook-wrap">
          <div class="eyebrow-tag">GÜNLÜK HAYATTA HUKUK</div>
          <h1 class="hook-title">{baslik_highlighted}</h1>
          <div class="gold-divider"></div>
          <div class="hook-sub">Yargıtay bu durumda ne karar veriyor?</div>
        </div>
        """
    elif scene_index == 2:
        center_html = f"""
        <div class="card-wrap">
          <div class="topic-crumb">{baslik_plain}</div>
          <div class="glass-card card-warn">
            <div class="card-badge badge-warn">SIK DÜŞÜLEN YANILGI</div>
            <p class="card-body">{metin}</p>
          </div>
        </div>
        """
    elif scene_index == 3:
        center_html = f"""
        <div class="card-wrap">
          <div class="topic-crumb">{baslik_plain}</div>
          <div class="glass-card card-gold">
            <div class="card-badge badge-gold">YARGITAY İLKESİ</div>
            <div class="daire-line">{daire}</div>
            <p class="card-body">{metin}</p>
          </div>
        </div>
        """
    else:
        center_html = f"""
        <div class="card-wrap">
          <div class="topic-crumb">{baslik_plain}</div>
          <div class="glass-card card-final">
            <div class="card-badge badge-final">KRİTİK ŞART VE İSTİSNA</div>
            <p class="card-body">{metin}</p>
            <div class="card-note">Mevzuat dayanakları ve detaylar açıklama kısmındadır.</div>
          </div>
        </div>
        """

    return f"""<!DOCTYPE html>
<html lang="tr">
<head>
<meta charset="UTF-8">
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    width: 1080px;
    height: 1920px;
    position: relative;
    overflow: hidden;
    background: radial-gradient(circle at 25% 22%, {c1} 0%, {c2} 58%, #050a14 100%);
    color: #f8fafc;
    font-family: 'Liberation Sans', 'DejaVu Sans', Arial, sans-serif;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    padding: 215px 108px 335px 78px;
  }}
  .bg-photo {{
    position: absolute;
    inset: 0;
    width: 1080px;
    height: 1920px;
    object-fit: cover;
    filter: brightness(0.62) contrast(1.08) saturate(0.88);
    z-index: 0;
  }}
  .bg-light-beam {{
    position: absolute;
    inset: 0;
    background:
      radial-gradient(circle at 78% 20%, rgba(212, 175, 55, 0.16) 0%, rgba(212, 175, 55, 0.0) 46%),
      linear-gradient(180deg,
        rgba(5, 10, 20, 0.80) 0%,
        rgba(7, 14, 28, 0.50) 34%,
        rgba(6, 12, 24, 0.78) 70%,
        rgba(4, 8, 16, 0.94) 100%);
    z-index: 1;
  }}
  .watermark {{
    position: absolute;
    right: -30px;
    bottom: 295px;
    width: 420px;
    height: 420px;
    opacity: 0.05;
    z-index: 1;
    pointer-events: none;
  }}
  .top-bar {{
    position: relative;
    z-index: 3;
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 16px;
  }}
  .cat-badge {{
    font-size: 21px;
    font-weight: 700;
    letter-spacing: 2.2px;
    color: #f3d77c;
    background: rgba(8, 15, 30, 0.72);
    border: 1.5px solid rgba(212, 175, 55, 0.58);
    padding: 11px 24px;
    border-radius: 999px;
  }}
  .steps-box {{
    display: flex;
    align-items: center;
    gap: 9px;
    background: rgba(8, 15, 30, 0.68);
    border: 1px solid rgba(255, 255, 255, 0.16);
    padding: 12px 18px;
    border-radius: 999px;
  }}
  .step-pill {{
    display: inline-block;
    width: 16px;
    height: 7px;
    border-radius: 99px;
    background: rgba(255, 255, 255, 0.24);
  }}
  .step-pill.done {{
    background: rgba(212, 175, 55, 0.62);
  }}
  .step-pill.active {{
    width: 38px;
    background: #f3d77c;
  }}
  .step-num {{
    margin-left: 6px;
    font-size: 19px;
    font-weight: 700;
    color: #e2e8f0;
    letter-spacing: 1px;
  }}
  .stage {{
    position: relative;
    z-index: 3;
    margin: auto 0;
    display: flex;
    flex-direction: column;
    justify-content: center;
  }}
  .hook-wrap {{
    display: flex;
    flex-direction: column;
    gap: 32px;
    background: rgba(7, 13, 26, 0.56);
    border: 1.5px solid rgba(212, 175, 55, 0.34);
    border-radius: 28px;
    padding: 48px 46px;
    box-shadow: 0 26px 68px rgba(0, 0, 0, 0.45);
  }}
  .eyebrow-tag {{
    font-size: 21px;
    font-weight: 700;
    letter-spacing: 3px;
    color: #d4af37;
  }}
  .hook-title {{
    font-family: 'Liberation Serif', 'DejaVu Serif', Georgia, serif;
    font-size: 66px;
    font-weight: 700;
    line-height: 1.17;
    color: #ffffff;
    letter-spacing: -0.5px;
  }}
  .hook-title .hl {{
    color: #f6dc86;
    border-bottom: 4px solid rgba(212, 175, 55, 0.78);
    padding-bottom: 2px;
  }}
  .gold-divider {{
    width: 136px;
    height: 6px;
    border-radius: 4px;
    background: linear-gradient(90deg, #d4af37, #f6dc86);
  }}
  .hook-sub {{
    font-size: 32px;
    font-weight: 600;
    color: #e2e8f0;
    line-height: 1.35;
  }}
  .card-wrap {{
    display: flex;
    flex-direction: column;
    gap: 24px;
  }}
  .topic-crumb {{
    font-family: 'Liberation Serif', 'DejaVu Serif', Georgia, serif;
    font-size: 30px;
    font-weight: 700;
    line-height: 1.3;
    color: #e2e8f0;
    padding-left: 18px;
    border-left: 4px solid rgba(212, 175, 55, 0.7);
    opacity: 0.94;
  }}
  .glass-card {{
    background: rgba(8, 16, 31, 0.84);
    border-radius: 26px;
    padding: 46px 44px;
    display: flex;
    flex-direction: column;
    gap: 26px;
    box-shadow: 0 28px 70px rgba(0, 0, 0, 0.52);
  }}
  .card-warn {{
    border: 1.5px solid rgba(245, 158, 11, 0.45);
    border-left: 9px solid #f59e0b;
  }}
  .card-gold {{
    border: 1.5px solid rgba(212, 175, 55, 0.55);
    border-left: 9px solid #d4af37;
  }}
  .card-final {{
    border: 2px solid rgba(243, 215, 124, 0.68);
    border-left: 9px solid #f3d77c;
    background: rgba(10, 20, 38, 0.88);
  }}
  .card-badge {{
    display: inline-block;
    width: fit-content;
    font-size: 21px;
    font-weight: 700;
    letter-spacing: 2.3px;
    padding: 9px 20px;
    border-radius: 10px;
  }}
  .badge-warn {{
    color: #fde68a;
    background: rgba(245, 158, 11, 0.18);
    border: 1px solid rgba(245, 158, 11, 0.45);
  }}
  .badge-gold {{
    color: #f6dc86;
    background: rgba(212, 175, 55, 0.18);
    border: 1px solid rgba(212, 175, 55, 0.48);
  }}
  .badge-final {{
    color: #091220;
    background: linear-gradient(90deg, #d4af37, #f6dc86);
  }}
  .daire-line {{
    font-size: 25px;
    font-weight: 700;
    color: #f3d77c;
    letter-spacing: 0.3px;
  }}
  .card-body {{
    font-size: 46px;
    font-weight: 700;
    line-height: 1.38;
    color: #ffffff;
    letter-spacing: -0.3px;
  }}
  .card-note {{
    margin-top: 6px;
    padding-top: 20px;
    border-top: 1px solid rgba(255, 255, 255, 0.15);
    font-size: 23px;
    color: #cbd5e1;
  }}
  .footer-bar {{
    position: relative;
    z-index: 3;
    display: flex;
    justify-content: space-between;
    align-items: center;
    padding-top: 22px;
    border-top: 1px solid rgba(255, 255, 255, 0.2);
    font-size: 23px;
    color: #cbd5e1;
  }}
  .brand {{
    color: #f3d77c;
    font-weight: 700;
  }}
</style>
</head>
<body>
  {bg_img_tag}
  <div class="bg-light-beam"></div>
  {_WATERMARK_SVG}
  <div class="top-bar">
    <div class="cat-badge">{kat}</div>
    <div class="steps-box">
      {dots_html}
      <span class="step-num">0{scene_index}/04</span>
    </div>
  </div>
  <div class="stage">
    {center_html}
  </div>
  <div class="footer-bar">
    <span>Genel hukuki bilgilendirme</span>
    <span class="brand">{marka}</span>
  </div>
</body>
</html>
"""


def render_blog_cover_html(
    blog_baslik: str,
    daire_ve_karar_no: str,
    kategori: str = "Hukuk",
    site_adi: str = "gulavukatlik.com",
) -> str:
    """1200x675 (16:9) gulavukatlik.com makale kapağı (liste, detay ve og:image için kesilmesiz)."""
    baslik = html.escape(str(blog_baslik))
    daire = html.escape(str(daire_ve_karar_no))
    kat = html.escape(_tr_upper(kategori or "Hukuk"))
    site = html.escape(str(site_adi))

    return f"""<!DOCTYPE html>
<html lang="tr">
<head>
<meta charset="UTF-8">
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    width: 1200px;
    height: 675px;
    position: relative;
    overflow: hidden;
    background: radial-gradient(circle at 82% 24%, #1b3860 0%, #0d1d36 55%, #07101f 100%);
    color: #f8fafc;
    font-family: 'Liberation Serif', 'DejaVu Serif', Georgia, 'Times New Roman', serif;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    padding: 54px 72px;
  }}
  .accent-left {{
    position: absolute;
    left: 0;
    top: 0;
    bottom: 0;
    width: 10px;
    background: linear-gradient(180deg, #d4af37 0%, #f3d77c 50%, #9b7d22 100%);
  }}
  .watermark {{
    position: absolute;
    right: 36px;
    top: 50%;
    transform: translateY(-50%);
    width: 340px;
    height: 340px;
    opacity: 0.065;
    pointer-events: none;
  }}
  .top-row {{
    position: relative;
    z-index: 2;
    display: flex;
    justify-content: space-between;
    align-items: center;
  }}
  .cat-badge {{
    font-family: 'Liberation Sans', 'DejaVu Sans', Arial, sans-serif;
    font-size: 18px;
    font-weight: 700;
    letter-spacing: 2.4px;
    color: #f3d77c;
    background: rgba(212, 175, 55, 0.16);
    border: 1.5px solid rgba(212, 175, 55, 0.55);
    padding: 9px 22px;
    border-radius: 999px;
  }}
  .brand-top {{
    font-family: 'Liberation Sans', 'DejaVu Sans', Arial, sans-serif;
    font-size: 17px;
    font-weight: 700;
    letter-spacing: 3px;
    color: #d4af37;
  }}
  .center {{
    position: relative;
    z-index: 2;
    max-width: 920px;
    display: flex;
    flex-direction: column;
    gap: 24px;
  }}
  h1 {{
    font-size: 50px;
    line-height: 1.18;
    color: #ffffff;
    letter-spacing: -0.4px;
  }}
  .daire {{
    display: inline-block;
    width: fit-content;
    background: rgba(212, 175, 55, 0.12);
    border-left: 5px solid #d4af37;
    padding: 13px 22px;
    font-family: 'Liberation Sans', 'DejaVu Sans', Arial, sans-serif;
    font-size: 21px;
    font-weight: 700;
    color: #f3d77c;
  }}
  .footer {{
    position: relative;
    z-index: 2;
    display: flex;
    justify-content: space-between;
    align-items: center;
    border-top: 1px solid rgba(255,255,255,0.16);
    padding-top: 18px;
    font-family: 'Liberation Sans', 'DejaVu Sans', Arial, sans-serif;
    font-size: 19px;
    color: #94a3b8;
  }}
  .site {{
    color: #d4af37;
    font-weight: 700;
    letter-spacing: 0.5px;
  }}
</style>
</head>
<body>
  <div class="accent-left"></div>
  {_WATERMARK_SVG}
  <div class="top-row">
    <div class="cat-badge">{kat}</div>
    <div class="brand-top">GÜL HUKUK • HUKUKİ BİLGİLENDİRME</div>
  </div>
  <div class="center">
    <h1>{baslik}</h1>
    <div class="daire">{daire}</div>
  </div>
  <div class="footer">
    <span>Mevzuat ve Yargıtay İçtihatları Işığında</span>
    <span class="site">{site}</span>
  </div>
</body>
</html>
"""
