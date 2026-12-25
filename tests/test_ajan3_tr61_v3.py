"""Ajan 3'ün TR61 v3 katsayı (#112) ve teminat kararı (#110) denetimi."""
import contextlib
import copy
import csv
from datetime import datetime, timedelta
import io
import json
import math
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from src import ajan2_analiz, ajan2_tr61_v3, ajan3_denetim, ajan3_tr61_v3
from src.ajan3_denetim import denetle, raporla
from src.simulasyon import il_anahtari_uret


ROOT = Path(__file__).resolve().parents[1]
ARSIV = ROOT / "data/ajan1/tr61/tr61-deprem-arsivi-task-result.json"
PORTFOY = ROOT / "data/policeler-tr61.csv"
# #112'de 25 Aralık'ta istenen ağırlıklar. Ajan 2 henüz eski ağırlıkları kullanıyorsa testte uygulanır,
# Ajan 2 güncellendiğinde aynı sonucu verdiği için değişiklik gerektirmez.
YENI = {k: v / 0.85 for k, v in {"pga": 30, "fault": 10, "density": 5, "frequency": 10,
                                 "maximum": 10, "mean": 5, "depth": 5, "energy": 10}.items()}


def ilce(satir):
    return il_anahtari_uret(satir["ilce"])


def yaz(yol, satirlar):
    with Path(yol).open("w", encoding="utf-8", newline="") as dosya:
        yazici = csv.DictWriter(dosya, fieldnames=list(satirlar[0]))
        yazici.writeheader()
        yazici.writerows(satirlar)


class V3DenetimTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ham = json.loads(ARSIV.read_text(encoding="utf-8"))
        cls.policeler = ajan3_tr61_v3.policeleri_oku(PORTFOY)
        cls.simdi = datetime.fromisoformat(
            cls.ham["payload"]["source_ref"]["fetched_at"].replace("Z", "+00:00")
        ).replace(microsecond=0) + timedelta(days=1)
        cls.analiz = cls.ajan2(cls.policeler)

    @classmethod
    def ajan2(cls, policeler, referans=None, yeni=True):
        """Ajan 2'yi gerçek CSV ile çalıştır, mesajını döndür."""
        with TemporaryDirectory() as tmp, patch.object(ajan2_analiz, "datetime", wraps=datetime) as saat, \
                contextlib.redirect_stdout(io.StringIO()):
            saat.now.return_value = cls.simdi
            tmp = Path(tmp)
            yaz(tmp / "p.csv", policeler)
            if referans:
                yaz(tmp / "r.csv", referans)
            agirlik = patch.object(ajan2_tr61_v3, "WEIGHTS", {**YENI, "age": 0, "branch": 0}, create=True)
            with agirlik if yeni else contextlib.nullcontext():
                tamam = ajan2_analiz.run_analysis(
                    ARSIV, tmp / "p.csv", tmp / "a2.json", tmp / "red.json", tr61_v3=True,
                    allow_subset=len({ilce(p) + p["il_anahtari"] for p in policeler}) < 43,
                    reference_path=tmp / "r.csv" if referans else None)
            if not tamam:
                raise AssertionError((tmp / "red.json").read_text(encoding="utf-8"))
            mesaj = json.loads((tmp / "a2.json").read_text(encoding="utf-8"))
        if yeni:
            for satir in mesaj["payload"]["output"]["bolge_riskleri"]:
                for ad in ("age", "branch"):
                    satir["bilesenler"].pop(ad, None)
        return mesaj

    def denet(self, mesaj, policeler=None, referans=None):
        return denetle(mesaj, self.simdi, self.ham, policeler or self.policeler, referans)

    def boz(self, degistir):
        mesaj = copy.deepcopy(self.analiz)
        degistir(mesaj["payload"]["output"])
        sonuc = self.denet(mesaj)
        self.assertEqual((sonuc["durum"], sonuc["hedef_ajan"]), ("red", "ajan2"))
        return sonuc

    def test_43_ilce_onaylanir_ve_issue_tablosuyla_ayni(self):
        sonuc = self.denet(self.analiz)
        self.assertEqual(sonuc["durum"], "onay", sonuc["gerekce"][:600])
        cikti = self.analiz["payload"]["output"]
        tablo = {(s["il_anahtari"], s["ilce"]): (s["risk_skoru"], s["prim_katsayisi"]) for s in cikti["bolge_riskleri"]}
        for anahtar, beklenen in {("ANTALYA", "Gazipaşa"): (35.8, 0.73), ("ANTALYA", "Alanya"): (42.0, 0.86),
                                  ("ISPARTA", "Merkez"): (49.9, 1.02), ("BURDUR", "Gölhisar"): (59.5, 1.22),
                                  ("BURDUR", "Merkez"): (63.3, 1.30)}.items():
            self.assertEqual(tablo[anahtar], beklenen, anahtar)
        katsayilar = [k for _, k in tablo.values()]
        self.assertEqual((sum(k < 1 for k in katsayilar), sum(k > 1 for k in katsayilar)), (19, 24))
        self.assertAlmostEqual(math.fsum(katsayilar) / 43, 1, delta=0.01)

    def test_eski_formul_reddedilir(self):
        mesaj = self.ajan2(self.policeler, yeni=False)
        if "age" not in mesaj["payload"]["output"]["bolge_riskleri"][0]["bilesenler"]:
            self.skipTest("Ajan 2 yeni formüle geçmiş")
        sonuc = self.denet(mesaj)
        self.assertEqual(sonuc["durum"], "red")
        self.assertIn("risk puanından çıkarılmalı", sonuc["gerekce"])

    def test_tutarli_ama_yanlis_risk_reddedilir(self):
        def degistir(c):
            for liste in (c["bolge_riskleri"], c["katsayi_referansi"]["ilce_riskleri"]):
                for satir in liste:
                    satir["risk_skoru"] = round(satir["risk_skoru"] + 5, 1)
            c["katsayi_referansi"]["ortalama_risk"] += 5
        alanlar = self.boz(degistir)["sorunlu_alanlar"]
        self.assertIn("payload.output.bolge_riskleri[0].risk_skoru", alanlar)
        self.assertIn("payload.output.katsayi_referansi.ortalama_risk", alanlar)

    def test_ortalamasi_bir_olmayan_referans_reddedilir(self):
        sonuc = self.boz(lambda c: c["katsayi_referansi"].update(ortalama_risk=40.0))
        self.assertIn("43 katsayının ortalaması 1 olmalı", sonuc["gerekce"])

    def test_eksik_veya_mukerrer_referans_ilcesi_reddedilir(self):
        for degistir in (lambda c: c["katsayi_referansi"]["ilce_riskleri"].pop(),
                         lambda c: c["katsayi_referansi"]["ilce_riskleri"].append(
                             c["katsayi_referansi"]["ilce_riskleri"][0])):
            self.assertIn("43 ilçeyi birer kez", self.boz(degistir)["gerekce"])

    def test_tl_fiyat_reddedilir(self):
        bozmalar = {
            "payload.output.bolge_riskleri[0].ortalama_onerilen_prim_tl":
                lambda c: c["bolge_riskleri"][0].update(ortalama_onerilen_prim_tl=100.0),
            "payload.output.prim_tutari": lambda c: c.update(prim_tutari=1),
            "payload.output.summary": lambda c: c.update(summary="Ortalama prim 12.500 TL"),
        }
        for alan, degistir in bozmalar.items():
            with self.subTest(alan):
                self.assertIn(alan, self.boz(degistir)["sorunlu_alanlar"])

    def test_tek_ilce_ve_kullanici_csvsi(self):
        secili = [p for p in self.policeler if ilce(p) == "GAZIPASA"]
        mesaj = self.ajan2(secili)
        self.assertEqual(mesaj["payload"]["output"]["bolge_riskleri"][0]["prim_katsayisi"], 0.73)
        sonuc = self.denet(mesaj, secili)
        self.assertEqual(sonuc["durum"], "onay", sonuc["gerekce"][:600])

        yuklenen = [dict(p, police_id="K-" + p["police_id"], bina_yasi="60" if p["bina_yasi"] else "",
                         teminat_tutari=str(float(p["teminat_tutari"]) * 2)) for p in self.policeler]
        secili = [p for p in yuklenen if ilce(p) == "GAZIPASA"]
        mesaj = self.ajan2(secili, yuklenen)
        self.assertEqual(mesaj["payload"]["output"]["bolge_riskleri"][0]["prim_katsayisi"], 0.73)
        sonuc = self.denet(mesaj, secili, yuklenen)
        self.assertEqual(sonuc["durum"], "onay", sonuc["gerekce"][:600])
        self.assertIn("uyuşmuyor", self.denet(mesaj, secili)["gerekce"])
        farkli = [dict(p, bina_yasi="1") if ilce(p) == "GAZIPASA" else p for p in yuklenen]
        self.assertIn("referans CSV ile uyuşmuyor", self.denet(mesaj, secili, farkli)["gerekce"])

    def test_fiyatsiz_csv_ve_portfoysuz_referans_onaylanir(self):
        mesaj = copy.deepcopy(self.analiz)
        for satir in mesaj["payload"]["output"]["katsayi_referansi"]["ilce_riskleri"]:
            satir.pop("portfoy", None)
        fiyatsiz = [{k: v for k, v in p.items() if k != "prim_tutari"} for p in self.policeler]
        self.assertEqual(self.denet(mesaj, fiyatsiz)["durum"], "onay")

    def test_karar_yonu_her_policede_denetlenir(self):
        kararlar = self.analiz["payload"]["output"]["teminat_kararlari"]
        self.assertEqual({k["karar"] for k in kararlar}, {"artır", "koru", "azalt", None})
        for yon in ("artır", "koru", "azalt"):
            sira = next(i for i, k in enumerate(kararlar) if k["karar"] == yon)
            yanlis = "koru" if yon != "koru" else "artır"
            sonuc = self.boz(lambda c: c["teminat_kararlari"][sira].update(karar=yanlis))
            self.assertEqual(sonuc["sorunlu_alanlar"], [f"payload.output.teminat_kararlari[{sira}].karar"])

    def test_dask_azaltma_ve_trafik_karari_reddedilir(self):
        kararlar = self.analiz["payload"]["output"]["teminat_kararlari"]
        dask = next(i for i, k in enumerate(kararlar) if k["police_turu"] == "DASK")
        self.assertIn("DASK zorunlu", self.boz(lambda c: c["teminat_kararlari"][dask].update(karar="azalt"))["gerekce"])
        trafik = next(p["police_id"] for p in self.policeler if p["police_turu"] == "Trafik")
        self.assertFalse(any(k["police_id"] == trafik for k in kararlar))
        sonuc = self.boz(lambda c: c["teminat_kararlari"].append(dict(kararlar[dask], police_id=trafik)))
        self.assertIn("Trafik poliçesine", sonuc["gerekce"])

    def test_girdi_puan_gerekce_ozet_ve_eksik_karar_reddedilir(self):
        kararlar = self.analiz["payload"]["output"]["teminat_kararlari"]
        i = next(n for n, k in enumerate(kararlar) if k["karar"])
        yol = f"payload.output.teminat_kararlari[{i}]"
        bozmalar = {
            f"{yol}.girdiler": lambda c: c["teminat_kararlari"][i]["girdiler"].update(bina_yasi=99),
            f"{yol}.puanlar": lambda c: c["teminat_kararlari"][i]["puanlar"].update(toplam=3),
            f"{yol}.neden": lambda c: c["teminat_kararlari"][i].update(neden="baska"),
            f"{yol}.deprem_teminati": lambda c: c["teminat_kararlari"][i].update(
                deprem_teminati=not c["teminat_kararlari"][i]["deprem_teminati"]),
            f"{yol}.gerekce": lambda c: c["teminat_kararlari"][i].update(gerekce="Bina 99 yaşında."),
            "payload.output.teminat_ozeti.artir": lambda c: c["teminat_ozeti"].update(artir=0),
            "payload.output.teminat_ozeti.tur_medyanlari":
                lambda c: c["teminat_ozeti"]["tur_medyanlari"].update(Konut=1),
            "payload.output.teminat_kararlari": lambda c: c["teminat_kararlari"].pop(i),
        }
        for alan, degistir in bozmalar.items():
            with self.subTest(alan):
                self.assertEqual(self.boz(degistir)["sorunlu_alanlar"], [alan])

    def test_denetlenmemis_oneri_onaylanmaz(self):
        for liste, alan in (("bolge_riskleri", "police_onerisi"), ("teminat_kararlari", "oneri")):
            sonuc = self.boz(lambda c: c[liste][0].update({alan: "En yakın fay 1 km uzakta, teminat artırılmalı."}))
            self.assertEqual(sonuc["sorunlu_alanlar"], [f"payload.output.{liste}[0].{alan}"])

    def test_bozuk_yapi_cokme_yerine_red_uretir(self):
        for alan in ("katsayi_referansi", "teminat_kararlari", "teminat_ozeti", "nufus_data_ref", "kapsam"):
            for deger in (None, [], {}, "x", 5, [None]):
                with self.subTest(alan=alan, deger=deger):
                    self.boz(lambda c: c.update({alan: deger}))

    def test_rapor_ve_tek_yon_uyarisi(self):
        rapor = raporla(self.analiz, "a2.json", self.simdi)
        ozet = self.analiz["payload"]["output"]["teminat_ozeti"]
        self.assertIn(self.denet(self.analiz)["yonetici_ozeti"], rapor)
        self.assertEqual((ozet["artir"], ozet["koru"], ozet["azalt"]), (43, 90, 14))
        self.assertIn("| BURDUR / Merkez |", rapor)
        self.assertIn("%30 üstünde", rapor)
        self.assertNotIn("Uyarı", rapor)
        self.assertNotIn("POL-", rapor)
        self.assertNotRegex(rapor, r"\bTL\b|₺")

        # Deprem teminatı olmayan Konut ve İş Yeri poliçelerinin tamamı "artır" çıkar.
        secili = [p for p in self.policeler
                  if p["police_turu"] in ("Konut", "İş Yeri") and p["deprem_teminati"] == "Hayır"]
        mesaj = self.ajan2(secili)
        sonuc = self.denet(mesaj, secili)
        self.assertEqual(sonuc["durum"], "onay", sonuc["gerekce"][:600])
        self.assertIn(f"Uyarı: {len(secili)} teminat kararının tamamı aynı yönde (artır)",
                      raporla(mesaj, "a2.json", self.simdi))

    def test_yonetici_ozeti_onaylanan_veriden_gelir(self):
        sonuc = self.denet(self.analiz)
        self.assertEqual(sonuc["one_cikan_sayilar"], {
            "ilce_sayisi": 43, "police_sayisi": 250, "ortalama_risk": 48.77,
            "en_yuksek_katsayi": {"ilce": "Burdur Merkez", "katsayi": 1.30},
            "en_dusuk_katsayi": {"ilce": "Gazipaşa", "katsayi": 0.73},
            "birin_altinda": 19, "bire_esit": 0, "birin_ustunde": 24, "artir": 43, "koru": 90, "azalt": 14})
        ozet = sonuc["yonetici_ozeti"]
        for parca in ("1,30 (Burdur Merkez, ortalamanın %30 üstünde)", "0,73 (Gazipaşa, ortalamanın %27 altında)",
                      "19 ilçe ortalamanın altında, 24 ilçe üstünde", "147 poliçenin 43 tanesinde artırma"):
            self.assertIn(parca, ozet)
        self.assertEqual(len(ozet.split(". ")), 4)
        self.assertNotRegex(ozet, r"\bTL\b|₺|POL-")

    def test_red_kararinda_ozet_yok(self):
        self.assertNotIn("yonetici_ozeti", self.boz(lambda c: c["bolge_riskleri"][0].update(risk_skoru=1)))

    def test_alt_kapsam_ozeti(self):
        secili = [p for p in self.policeler if ilce(p) == "KEMER"]  # Antalya ve Burdur'da birer Kemer var.
        ozet = self.denet(self.ajan2(secili), secili)["one_cikan_sayilar"]
        self.assertEqual({ozet["en_yuksek_katsayi"]["ilce"], ozet["en_dusuk_katsayi"]["ilce"]},
                         {"Antalya Kemer", "Burdur Kemer"})
        secili = [p for p in self.policeler if ilce(p) == "GAZIPASA"]
        ozet = self.denet(self.ajan2(secili), secili)["yonetici_ozeti"]
        self.assertIn("İlçenin katsayısı 0,73 (Gazipaşa, ortalamanın %27 altında).", ozet)
        self.assertNotIn("En yüksek", ozet)

    def test_komut_satiri(self):
        with TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            yaz(tmp / "p.csv", [{k: v for k, v in p.items() if k != "prim_tutari"} for p in self.policeler])
            for ad, bozuk in (("onay", False), ("red", True)):
                mesaj = copy.deepcopy(self.analiz)
                if bozuk:
                    mesaj["payload"]["output"]["bolge_riskleri"][0]["prim_katsayisi"] += 0.1
                (tmp / f"{ad}.json").write_text(json.dumps(mesaj, ensure_ascii=False), encoding="utf-8")
                komut = ["ajan3_denetim.py", "--input", str(tmp / f"{ad}.json"), "--ajan1-input", str(ARSIV),
                         "--policeler", str(tmp / "p.csv"), "--decision", str(tmp / f"{ad}-karar.json"),
                         "--report", str(tmp / f"{ad}.md")]
                with patch.object(sys, "argv", komut), patch.object(ajan3_denetim, "datetime", wraps=datetime) as saat, \
                        contextlib.redirect_stdout(io.StringIO()):
                    saat.now.return_value = self.simdi
                    self.assertEqual(ajan3_denetim.main(), int(bozuk))
                self.assertEqual(json.loads((tmp / f"{ad}-karar.json").read_text(encoding="utf-8"))["durum"], ad)
                self.assertEqual("yonetici_ozeti" in (tmp / f"{ad}-karar.json").read_text(encoding="utf-8"), not bozuk)
                self.assertEqual((tmp / f"{ad}.md").exists(), not bozuk)


if __name__ == "__main__":
    unittest.main()
