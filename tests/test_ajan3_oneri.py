"""Ajan 3 öneri cümlesi denetimi: gerçek ajan cümleleri kabul, bozulmuşları red (#111)."""
from collections import defaultdict
from datetime import date
import json
from pathlib import Path
import re
import unittest

from src import ajan3_oneri, ajan3_tr61_v3
from src.ajan2_tr61_v3 import analyze_v3
from src.ajan3_tr61 import portfoy_grupla


ROOT = Path(__file__).resolve().parents[1]
DASK, KONUT, IS_YERI, BURDUR = "POL-00059", "POL-00042", "POL-00203", "BURDUR/MERKEZ"
# docs/coklu-arac-testi.md içinde Codex ve Claude Code'un yazdığı cümleler. O günkü arşivle yazıldıkları için
# değişen sayılar DONMUS'ta sabittir: ilçe: (katsayı, son 10 yıldaki deprem). Arşiv yenilenince test bozulmaz.
DONMUS = {"Gölhisar": (1.22, 127), "Çeltikçi": (0.76, 11)}
AJAN_CUMLELERI = (
    ("BURDUR/GOLHISAR", "Gölhisar’da beklenen 0,35 g yer ivmesi ve son 10 yıldaki 127 deprem riski yükseltiyor. Önce süresi "
     "dolmuş 3 poliçe yenilenmeli, sonra 3 poliçede mevcut teminat korunmalı."),
    ("BURDUR/GOLHISAR", "Beklenen yer ivmesinin 0,35 g olduğu Gölhisar'da son 10 yılda 127 deprem görülmüş ve risk ortalamanın "
     "%22 üstünde. Önce süresi dolmuş 3 poliçe yenilenmeli, mevcut teminatlar da korunmalı."),
    ("BURDUR/CELTIKCI", "Çeltikçi'de risk ortalamanın %24 altında; en yakın fay 28 km uzakta ve son 10 yılda yalnızca 11 deprem "
     "kaydedilmiş. Süresi dolmuş 5 poliçe önce yenilenmeli, ardından yüksek teminatlı 1 poliçede bedel düşürülebilir."),
    (DASK, "23 yaşındaki binanın bulunduğu ilçede son 10 yılda 127 deprem kaydedilmiş. DASK bedeli medyanın %19 altında. "
     "Süresi 22 Mart 2025’te dolan poliçe önce yenilenmeli, ardından orta düzeydeki bedel korunmalı."),
    (DASK, "Gölhisar'da katsayı 1,22 ve en yakın fay 6,2 km uzakta, buna karşın DASK poliçesinin süresi 22 Mart 2025'te dolmuş. "
     "Önce yenilenmeli, 23 yaşındaki binanın teminatı güncel beyanla korunmalı."),
)


class OneriDenetimTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ham = json.loads((ROOT / "data/ajan1/tr61/tr61-deprem-arsivi-task-result.json").read_text(encoding="utf-8"))
        tehlikeler = ham["payload"]["output"]["ilce_tehlike_ozeti"]
        policeler = ajan3_tr61_v3.policeleri_oku(ROOT / "data/policeler-tr61.csv")
        satirlar, referans, kararlar, _ = analyze_v3(tehlikeler, policeler)
        gruplar, bugun, ilceler = portfoy_grupla(policeler), date(2026, 12, 24), defaultdict(dict)
        for k in kararlar:
            ilceler[k["il_anahtari"], k["ilce_anahtari"]][k["police_id"]] = k
        cls.veri = {}
        for h in tehlikeler:
            anahtar = (h["il_anahtari"], h["ilce_anahtari"])
            s = next(s for s in satirlar if (s["il_anahtari"], s["ilce_anahtari"]) == anahtar)
            v = cls.veri["/".join(anahtar)] = ajan3_oneri.ilce_verisi(
                h, s["risk_skoru"], referans["ortalama_risk"], s["prim_katsayisi"], gruplar[anahtar],
                list(ilceler[anahtar].values()), bugun)
            for p in gruplar[anahtar]:
                k = ilceler[anahtar].get(p["police_id"])
                if k and k["karar"]:
                    cls.veri[p["police_id"]] = ajan3_oneri.police_verisi(v, p, k, bugun)
        skill = (ROOT / "skills/ajan2-teminat-onerisi/SKILL.md").read_text(encoding="utf-8")
        cls.iyi = dict(zip((DASK, KONUT, IS_YERI, BURDUR), [s[2:] for s in skill.splitlines() if s.startswith("> ")]))

        cls.ornekler = [(cls.veri[k], metin) for k, metin in cls.iyi.items()]
        for k, metin in AJAN_CUMLELERI:
            veri = cls.veri[k]
            katsayi, deprem = DONMUS[veri["ilce"]]
            cls.ornekler.append(({**veri, "deprem_10": deprem, "oranlar": {**veri["oranlar"], "ortalama": katsayi},
                                  "adli": {**veri["adli"], "katsayı": [katsayi]}}, metin))

    def sorun(self, anahtar, metin):
        veri = self.veri[anahtar] if isinstance(anahtar, str) else anahtar
        return "; ".join(ajan3_oneri.cumleyi_denetle(metin, veri))

    def test_gercek_ajan_cumleleri_kabul_edilir(self):
        for anahtar, metin in self.ornekler:
            with self.subTest(metin):
                self.assertEqual(self.sorun(anahtar, metin), "")

    def test_her_sayi_degisikligi_yakalanir(self):
        for anahtar, metin in self.ornekler:
            for m in re.finditer(r"\d+", metin):
                if metin[m.start():].startswith("10 yıl"):
                    continue
                bozuk = metin[:m.start()] + str(int(m.group()) + 1).zfill(len(m.group())) + metin[m.end():]
                with self.subTest(bozuk):
                    self.assertIn("uyuşmuyor", self.sorun(anahtar, bozuk))

    def test_dogru_sayi_yanlis_anlamda_reddedilir(self):
        d = self.iyi[DASK]
        for eski, yeni in (("6,2 km", "23 km"), ("23 yaşındaki", "6 yaşındaki"), ("en büyük deprem 5,3", "en büyük deprem 1,22"),
                           ("en yakın fay 6,2 km uzakta", "katsayı 5,3")):
            with self.subTest(yeni):
                self.assertIn(eski, d)
                self.assertIn("uyuşmuyor", self.sorun(DASK, d.replace(eski, yeni)))
        b = self.iyi[BURDUR]
        self.assertIn("uyuşmuyor", self.sorun(BURDUR, b.replace("5'inin", "2'sinin")))
        self.assertIn("uyuşmuyor", self.sorun(BURDUR, b.replace("2 poliçenin teminatı", "5 poliçenin teminatı")))

    def test_karar_yonu(self):
        ekle = self.iyi[KONUT]
        artir = ekle.replace("eklenmeli", "eklenmeli ve teminat artırılmalı")
        self.assertEqual(self.sorun(KONUT, artir), "")
        for yanlis in ("artırılmamalı", "artırılmasın", "artırılamaz", "artırılması gerekmez", "artırmaya gerek yok",
                       "artırılması önerilmez"):
            with self.subTest(yanlis):
                self.assertIn("kararın tersi", self.sorun(KONUT, artir.replace("artırılmalı", yanlis)))
        for dogru in ("artırılması gerekmektedir", "artırılması önerilir"):
            self.assertEqual(self.sorun(KONUT, artir.replace("artırılmalı", dogru)), "")
        self.assertIn("azalt önerilmiş", self.sorun(DASK, self.iyi[DASK].replace("korunmalı", "azaltılmalı")))
        self.assertIn("artır önerilmiş", self.sorun(IS_YERI, self.iyi[IS_YERI].replace("azaltılabilir", "artırılmalı")))
        risk = self.iyi[DASK].replace("6,2 km uzakta", "6,2 km uzakta, bu riski artırıyor")
        self.assertEqual(self.sorun(DASK, risk), "")

    def test_suresi_dolmus_police_devam_ediyor_yazilamaz(self):
        d = self.iyi[DASK]
        self.assertIn("22 Mart 2025'te dolmuş", d)
        for yanlis in ("22 Mart 2025'te devam ediyor", "22 Mart 2025'e kadar sürüyor", "22 Mart 2025'te dolmamış"):
            with self.subTest(yanlis):
                self.assertIn("devam ediyor yazılmış", self.sorun(DASK, d.replace("22 Mart 2025'te dolmuş", yanlis)))
        self.assertEqual(self.sorun(DASK, d.replace("2025'te dolmuş", "2025'te dolduğu için artık geçerli değil")), "")

    def test_olumsuz_yan_cumle_reddedilir(self):
        d, b = self.iyi[DASK], self.iyi[BURDUR]
        self.assertIn("kararın tersi", self.sorun(DASK, d.replace("korunmalı.", "korunması öncelik olmamalı.")))
        eki = b.rstrip(".") + ". Öncelik süresi dolan 5 poliçenin yenilenmesi {}."
        self.assertIn("kararın tersi", self.sorun(BURDUR, eki.format("olmamalı")))
        self.assertEqual(self.sorun(BURDUR, eki.format("olmalı")), "")

    def test_diger_kurallar(self):
        d, k = self.iyi[DASK], self.iyi[KONUT]
        for anahtar, metin, beklenen in (
            (KONUT, k.replace("%27 altında", "%27 üstünde"), "uyuşmuyor"),
            (KONUT, k.replace("ortalamanın %27 altında", "ortalamanın üstünde"), "karşılaştırma yanlış"),
            (KONUT, k.replace("teminatı yok", "teminatı var"), "var yazılmış"),
            (DASK, d.replace("önce yenilenmeli, bedel güncel beyanla korunmalı", "bedel korunmalı, sonra yenilenmeli"), "önce yenileme"),
            (DASK, d.replace("korunmalı.", "korunmalı ya da poliçe iptal edilmeli."), "iptal"),
            (DASK, d.replace("korunmalı.", "korunmalı. Hasar kesinlikle karşılanır."), "garantisi"),
            (DASK, d.replace("korunmalı.", "korunmalı, primi düşük kalır."), "fiyat"),
            (DASK, d.replace("korunmalı.", "korunmalı (POL-00059)."), "poliçe numarası"),
            (DASK, d.replace("Gölhisar", "Kaş"), "başka yer adı"),
            (DASK, d.replace("6,2", "6.2"), "virgülle"),
            (DASK, "Süresi dolmuş, önce yenilenmeli ve bedel korunmalı.", "somut veri"),
            (BURDUR, self.iyi[BURDUR].replace("ardından 2 poliçenin", "ardından iki poliçenin"), "rakamla"),
            (BURDUR, " ", "öneri boş"),
        ):
            with self.subTest(metin):
                self.assertIn(beklenen, self.sorun(anahtar, metin))
        gecerli = next(k for k, v in self.veri.items() if v["karar"] == "koru" and not v["dolmus"])
        metin = f"Bina {self.veri[gecerli]['yas'][0]:g} yaşında, katsayı {self.veri[gecerli]['oranlar']['ortalama']:.2f}. ".replace(".", ",", 1)
        self.assertNotIn("dolmamış", self.sorun(gecerli, metin + "Teminat korunmalı."))
        self.assertIn("dolmamış", self.sorun(gecerli, metin + "Süresi dolmuş, yenilenmeli ve teminat korunmalı."))


if __name__ == "__main__":
    unittest.main()
