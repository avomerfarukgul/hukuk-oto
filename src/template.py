import html


def render_card_html(kart_baslik: str, daire_ve_karar_no: str, kart_ozet: str, sayfa_adi: str = "@avukatomerfarukgul") -> str:
    """1080x1350 Instagram Yargıtay Kararı kartı HTML şablonunu üretir."""
    baslik = html.escape(str(kart_baslik))
    daire = html.escape(str(daire_ve_karar_no))
    ozet = html.escape(str(kart_ozet))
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
    background: linear-gradient(155deg, #0b1628 0%, #132743 60%, #091220 100%);
    color: #f8fafc;
    font-family: 'Liberation Serif', 'DejaVu Serif', Georgia, 'Times New Roman', serif;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    padding: 80px;
  }}
  .top-tag {{
    display: inline-block;
    font-family: 'Liberation Sans', 'DejaVu Sans', Arial, sans-serif;
    font-size: 24px;
    font-weight: 700;
    letter-spacing: 3px;
    text-transform: uppercase;
    color: #d4af37;
    border-bottom: 3px solid #d4af37;
    padding-bottom: 12px;
    width: fit-content;
  }}
  .main {{
    margin-top: 40px;
    margin-bottom: auto;
  }}
  h1 {{
    font-size: 62px;
    line-height: 1.2;
    color: #ffffff;
    margin-top: 40px;
    margin-bottom: 42px;
  }}
  .karar-box {{
    background: rgba(212, 175, 55, 0.12);
    border-left: 6px solid #d4af37;
    padding: 28px 34px;
    margin-bottom: 44px;
    font-family: 'Liberation Sans', 'DejaVu Sans', Arial, sans-serif;
    font-size: 26px;
    font-weight: 600;
    color: #f3d77c;
  }}
  .ozet {{
    font-family: 'Liberation Sans', 'DejaVu Sans', Arial, sans-serif;
    font-size: 36px;
    line-height: 1.55;
    color: #e2e8f0;
  }}
  .footer {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    border-top: 1px solid rgba(255,255,255,0.18);
    padding-top: 28px;
    font-family: 'Liberation Sans', 'DejaVu Sans', Arial, sans-serif;
    font-size: 26px;
    color: #94a3b8;
  }}
  .brand {{
    color: #d4af37;
    font-weight: 700;
  }}
</style>
</head>
<body>
  <div class="top-tag">GÜNÜN YARGITAY KARARI</div>
  <div class="main">
    <h1>{baslik}</h1>
    <div class="karar-box">{daire}</div>
    <p class="ozet">{ozet}</p>
  </div>
  <div class="footer">
    <span>Detaylar açıklamada</span>
    <span class="brand">{marka}</span>
  </div>
</body>
</html>
"""
