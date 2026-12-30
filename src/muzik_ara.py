"""Instagram'ın üçüncü taraf kullanımına açık müziklerinde arar. Yalnız okur, hiçbir şey yayınlamaz."""
from __future__ import annotations

import os
import sys

from bot import env_required, http_request_with_retry


def ara(sorgu: str) -> list[dict]:
    params = {
        "audio_type": "music",
        "user_id": env_required("INSTAGRAM_USER_ID"),
        "access_token": env_required("INSTAGRAM_ACCESS_TOKEN"),
    }
    if sorgu:
        params["search_query"] = sorgu
    return http_request_with_retry("GET", "https://graph.facebook.com/v22.0/ig_audio", retries=1, params=params).json().get("audio", [])


if __name__ == "__main__":
    hata = False
    for sorgu in [s.strip() for s in os.getenv("SORGULAR", "").split("|")]:
        print(f"## {sorgu or '(gündemdekiler)'}")
        try:
            for ses in ara(sorgu)[:15]:
                print(f"{ses.get('audio_id')} | {ses.get('title')} | {ses.get('display_artist')} | {int(ses.get('duration_in_ms') or 0) // 1000} sn")
        except Exception as exc:  # erişim anahtarı günlüğe yazılmasın diye yalnız türü ve kodu
            yanit = getattr(getattr(exc, "__cause__", None), "response", None)
            print(f"HATA {type(exc).__name__}: {str(exc).split('HTTP ')[-1][:300] if 'access_token=' not in str(exc) else 'ayrıntı gizlendi'} {getattr(yanit, 'status_code', '')}")
            hata = True
    sys.exit(1 if hata else 0)
