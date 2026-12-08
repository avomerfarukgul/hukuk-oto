import html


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


def render_card_html(
    kart_baslik: str,
    daire_ve_karar_no: str,
    kart_ozet: str,
    pratik_sonuc: str,
    kategori: str = "Hukuk",
    sayfa_adi: str = "@avukatomerfarukgul",
) -> str:
    """1080x1350 kurumsal Yargıtay Kararı kartı (Blog kapak + Telegram önizleme)."""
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


def render_reels_hook_html(
    kart_baslik: str,
    kategori: str = "Hukuk",
    sayfa_adi: str = "@avukatomerfarukgul",
) -> str:
    """1080x1920 Reels Sahne 1 (0 - 3.5 sn): Kaydırmayı durduran kurumsal kanca ekranı."""
    baslik = html.escape(str(kart_baslik))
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
    height: 1920px;
    position: relative;
    overflow: hidden;
    background: radial-gradient(circle at 50% 28%, #1a3760 0%, #0c1b33 55%, #060e1c 100%);
    color: #f8fafc;
    font-family: 'Liberation Serif', 'DejaVu Serif', Georgia, 'Times New Roman', serif;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    padding: 230px 110px 330px 90px;
  }}
  .watermark {{
    position: absolute;
    left: 50%;
    top: 50%;
    transform: translate(-50%, -50%);
    width: 680px;
    height: 680px;
    opacity: 0.045;
    pointer-events: none;
  }}
  .top-block {{
    position: relative;
    z-index: 2;
    display: flex;
    align-items: center;
    gap: 20px;
  }}
  .cat-badge {{
    font-family: 'Liberation Sans', 'DejaVu Sans', Arial, sans-serif;
    font-size: 24px;
    font-weight: 700;
    letter-spacing: 2.5px;
    color: #f3d77c;
    background: rgba(212, 175, 55, 0.16);
    border: 2px solid rgba(212, 175, 55, 0.55);
    padding: 12px 28px;
    border-radius: 999px;
  }}
  .center-block {{
    position: relative;
    z-index: 2;
    display: flex;
    flex-direction: column;
    gap: 44px;
  }}
  h1 {{
    font-size: 74px;
    line-height: 1.18;
    color: #ffffff;
    letter-spacing: -0.6px;
  }}
  .gold-bar {{
    width: 150px;
    height: 6px;
    background: linear-gradient(90deg, #d4af37, #f3d77c);
    border-radius: 4px;
  }}
  .sub-prompt {{
    font-family: 'Liberation Sans', 'DejaVu Sans', Arial, sans-serif;
    font-size: 36px;
    font-weight: 600;
    color: #f3d77c;
    letter-spacing: 0.5px;
  }}
  .footer {{
    position: relative;
    z-index: 2;
    font-family: 'Liberation Sans', 'DejaVu Sans', Arial, sans-serif;
    font-size: 28px;
    font-weight: 700;
    color: #d4af37;
    letter-spacing: 0.5px;
  }}
</style>
</head>
<body>
  {_WATERMARK_SVG}
  <div class="top-block">
    <div class="cat-badge">{kat}</div>
  </div>
  <div class="center-block">
    <h1>{baslik}</h1>
    <div class="gold-bar"></div>
    <div class="sub-prompt">Yargıtay yerleşik içtihadı ne diyor?</div>
  </div>
  <div class="footer">{marka}</div>
</body>
</html>
"""


def render_reels_detail_html(
    kart_baslik: str,
    daire_ve_karar_no: str,
    kart_ozet: str,
    pratik_sonuc: str,
    kategori: str = "Hukuk",
    sayfa_adi: str = "@avukatomerfarukgul",
) -> str:
    """1080x1920 Reels Sahne 2 (3.5 - 12 sn): Reels güvenli alanlarına tam oturan karar kartı."""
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
    height: 1920px;
    position: relative;
    overflow: hidden;
    background: radial-gradient(circle at 85% 15%, #193459 0%, #0d1d36 52%, #07101f 100%);
    color: #f8fafc;
    font-family: 'Liberation Serif', 'DejaVu Serif', Georgia, 'Times New Roman', serif;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    padding: 200px 115px 310px 80px;
  }}
  .watermark {{
    position: absolute;
    right: -30px;
    bottom: 290px;
    width: 440px;
    height: 440px;
    opacity: 0.045;
    pointer-events: none;
  }}
  .header-row {{
    position: relative;
    z-index: 2;
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 16px;
  }}
  .top-tag {{
    font-family: 'Liberation Sans', 'DejaVu Sans', Arial, sans-serif;
    font-size: 21px;
    font-weight: 700;
    letter-spacing: 2.6px;
    color: #d4af37;
    border-bottom: 3px solid #d4af37;
    padding-bottom: 10px;
  }}
  .cat-badge {{
    font-family: 'Liberation Sans', 'DejaVu Sans', Arial, sans-serif;
    font-size: 19px;
    font-weight: 700;
    letter-spacing: 1.8px;
    color: #f3d77c;
    background: rgba(212, 175, 55, 0.14);
    border: 1.5px solid rgba(212, 175, 55, 0.45);
    padding: 9px 20px;
    border-radius: 999px;
  }}
  .main {{
    position: relative;
    z-index: 2;
    margin-top: 38px;
    margin-bottom: auto;
    display: flex;
    flex-direction: column;
    gap: 34px;
  }}
  h1 {{
    font-size: 54px;
    line-height: 1.2;
    color: #ffffff;
  }}
  .karar-box {{
    background: rgba(212, 175, 55, 0.12);
    border-left: 6px solid #d4af37;
    padding: 24px 28px;
    font-family: 'Liberation Sans', 'DejaVu Sans', Arial, sans-serif;
    font-size: 25px;
    font-weight: 700;
    color: #f3d77c;
  }}
  .ozet {{
    font-family: 'Liberation Sans', 'DejaVu Sans', Arial, sans-serif;
    font-size: 34px;
    line-height: 1.55;
    color: #e2e8f0;
  }}
  .sonuc-box {{
    background: rgba(255, 255, 255, 0.06);
    border: 1.5px solid rgba(212, 175, 55, 0.4);
    border-radius: 16px;
    padding: 30px 32px;
    margin-top: 8px;
  }}
  .sonuc-label {{
    font-family: 'Liberation Sans', 'DejaVu Sans', Arial, sans-serif;
    font-size: 21px;
    font-weight: 700;
    letter-spacing: 2.2px;
    color: #d4af37;
    margin-bottom: 14px;
  }}
  .sonuc-text {{
    font-family: 'Liberation Sans', 'DejaVu Sans', Arial, sans-serif;
    font-size: 30px;
    line-height: 1.5;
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
    <span>Detaylar açıklamada</span>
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
