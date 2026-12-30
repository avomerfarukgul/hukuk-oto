"""Ağa çıkmadan fotoğraflı gönderi denemesi: python3 -m unittest discover -s test"""
import hashlib, json, os, sys, tempfile, unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import bot

JPEG = b"\xff\xd8\xff\xe0deneme"


class Yanit:
    def __init__(self, veri):
        self._veri, self.text = veri, json.dumps(veri)

    def json(self):
        return self._veri


class GorselTesti(unittest.TestCase):
    def setUp(self):
        gecici = tempfile.TemporaryDirectory()
        self.addCleanup(gecici.cleanup)
        self.kok = Path(gecici.name).resolve()
        (self.kok / "icerik").mkdir()
        self.istekler, self.facebook_hata = [], False
        ortam = {k: "x" for k in ("INSTAGRAM_USER_ID", "INSTAGRAM_ACCESS_TOKEN", "FACEBOOK_PAGE_ID", "FACEBOOK_PAGE_ACCESS_TOKEN")}
        ortam.update(INSTAGRAM_USER_ID="ig", FACEBOOK_PAGE_ID="fb", DRY_RUN="false", IKINCI_PAYLASIM="false", ICERIK_DOSYASI="icerik/a.json")
        for yama in (
            mock.patch.dict(os.environ, ortam),
            mock.patch.object(bot, "ROOT_DIR", self.kok),
            mock.patch.object(bot, "DATA_FILE", self.kok / "data" / "p.json"),
            mock.patch.object(bot, "http_request_with_retry", self.istek),
            mock.patch.object(bot, "upload_to_cloudinary", lambda yol, tur, klasor, ad: f"https://cdn/{Path(yol).name}?{tur}"),
            mock.patch.object(bot, "send_telegram_error", lambda m: None),
            mock.patch.object(bot.time, "sleep", lambda s: None),
        ):
            yama.start()
            self.addCleanup(yama.stop)

    def istek(self, yontem, url, **k):
        self.istekler.append((yontem, url.split(".0/", 1)[-1], k))
        if url.endswith("/feed") and self.facebook_hata:
            raise RuntimeError("feed hatası")
        if yontem == "GET":
            return Yanit({"data": []} if url.endswith("/media") else {"status_code": "FINISHED"})
        if "video_reels" in url:
            return Yanit({"video_id": "v1", "upload_url": "https://yukle"})
        return Yanit({"id": f"id{len(self.istekler)}"})

    def yaz(self, sayi=3, veri=JPEG, **ek):
        icerik = dict(yayin_tarihi=datetime.now(timezone(timedelta(hours=3))).date().isoformat(), kanallar=["instagram", "facebook"], gundem_konusu="k", kart_baslik="b", daire_ve_karar_no="4857 m. 53", kaynak_url="u", instagram_caption="Genel bilgilendirme amaçlıdır.")
        if sayi is not None:
            icerik["gorseller"] = []
            for i in range(sayi):
                (self.kok / f"icerik/{i}.jpg").write_bytes(veri)
                icerik["gorseller"].append(dict(dosya=f"icerik/{i}.jpg", sha256=hashlib.sha256(veri).hexdigest()))
        icerik.update(ek)
        ham = json.dumps(icerik).encode()
        (self.kok / "icerik/a.json").write_bytes(ham)
        os.environ["ICERIK_SHA256"] = hashlib.sha256(ham).hexdigest()

    def gonderilen(self, son):
        return [k for y, u, k in self.istekler if y == "POST" and u.endswith(son)]

    def test_kaydirmali(self):
        self.yaz(3)
        bot.main()
        taslaklar = [k["json"] for k in self.gonderilen("ig/media")]
        self.assertEqual([t.get("image_url", "").split("?")[0] for t in taslaklar[:3]], [f"https://cdn/{i}.jpg" for i in range(3)])
        self.assertEqual((taslaklar[3]["media_type"], len(taslaklar[3]["children"])), ("CAROUSEL", 3))
        self.assertIn("caption", taslaklar[3])
        self.assertEqual([k["retries"] for k in self.gonderilen("media_publish") + self.gonderilen("fb/feed")], [1, 1])
        self.assertEqual(len(json.loads(self.gonderilen("fb/feed")[0]["data"]["attached_media"])), 3)
        self.assertTrue(json.loads(bot.DATA_FILE.read_text())[0]["facebookReelId"])

    def test_tek_gorsel(self):
        self.yaz(1)
        bot.main()
        self.assertEqual(len(self.gonderilen("ig/media")), 1)
        self.assertIn("caption", self.gonderilen("ig/media")[0]["json"])

    def test_facebook_hatasi_arsivi_bozmaz(self):
        self.facebook_hata = True
        self.yaz(2)
        bot.main()
        kayit = json.loads(bot.DATA_FILE.read_text())[0]
        self.assertTrue(kayit["instagramMediaId"])
        self.assertEqual(kayit["facebookReelId"], "")

    def test_gecersizler_gonderilmez(self):
        gecersiz = [dict(sayi=0), dict(sayi=11), dict(sayi=1, veri=b"\x89PNG"), dict(sayi=1, video_dosyasi="v", video_sha256="s"), dict(sayi=1, muzik=dict(audio_id="1")), dict(sayi=None, video_dosyasi="icerik/a.json", video_sha256="0", muzik=dict(audio_id="1")), dict(sayi=None), dict(sayi=1, gorseller=[dict(dosya="icerik/0.jpg", sha256="0")]), dict(sayi=1, gorseller=[dict(dosya="../x.jpg", sha256="0")])]
        for durum in gecersiz:
            with self.subTest(durum=str(durum)[:60]):
                self.yaz(**durum)
                self.assertRaises(RuntimeError, bot.main)
        self.assertFalse([i for i in self.istekler if i[0] == "POST"])

    def test_muzikli_reels_ve_facebook_fotograf(self):
        (self.kok / "icerik/v.mp4").write_bytes(b"video")
        self.yaz(3, video_dosyasi="icerik/v.mp4", video_sha256=hashlib.sha256(b"video").hexdigest(), muzik=dict(audio_id="587", muzik_sesi=80))
        bot.main()
        taslak = self.gonderilen("ig/media")
        self.assertEqual(len(taslak), 1)
        self.assertEqual(taslak[0]["json"]["audio_configuration"], {"audio_id": "587", "audio_volume": 80, "video_volume": 100})
        self.assertEqual(len(json.loads(self.gonderilen("fb/feed")[0]["data"]["attached_media"])), 3)
        self.assertFalse(self.gonderilen("fb/video_reels"))

    def test_bozuk_muzik_gonderilmez(self):
        (self.kok / "icerik/v.mp4").write_bytes(b"video")
        for muzik in ({}, {"audio_id": "a"}, {"audio_id": "1", "muzik_sesi": 0}, {"audio_id": "1", "video_sesi": 101}):
            self.yaz(None, video_dosyasi="icerik/v.mp4", video_sha256=hashlib.sha256(b"video").hexdigest(), muzik=muzik)
            self.assertRaises(RuntimeError, bot.main)
        self.assertFalse([i for i in self.istekler if i[0] == "POST"])

    def test_video_yolu_ayni(self):
        (self.kok / "icerik/v.mp4").write_bytes(b"video")
        self.yaz(None, video_dosyasi="icerik/v.mp4", video_sha256=hashlib.sha256(b"video").hexdigest())
        bot.main()
        self.assertEqual(self.gonderilen("ig/media")[0]["json"]["media_type"], "REELS")
        self.assertNotIn("audio_configuration", self.gonderilen("ig/media")[0]["json"])
        self.assertTrue(self.gonderilen("fb/video_reels"))


if __name__ == "__main__":
    unittest.main()
