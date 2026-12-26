"""TR61 arşiviyle Ajan 3 bağımsız denetim testleri."""
import copy
import csv
from datetime import datetime, timedelta
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from src import ajan2_analiz
from src.ajan3_denetim import denetle, raporla


ROOT = Path(__file__).resolve().parents[1]


class Tr61DenetimTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        arsiv = ROOT / "data/ajan1/tr61/tr61-deprem-arsivi-task-result.json"
        portfoy = ROOT / "tests/fixtures/policeler-tr61-v2-legacy.csv"
        cls.ham = json.loads(arsiv.read_text(encoding="utf-8"))
        with portfoy.open(encoding="utf-8-sig", newline="") as dosya:
            cls.policeler = list(csv.DictReader(dosya))
        cls.simdi = datetime.fromisoformat(
            cls.ham["payload"]["source_ref"]["fetched_at"].replace("Z", "+00:00")
        ).replace(microsecond=0) + timedelta(days=1)
        with TemporaryDirectory() as tmp, patch.object(ajan2_analiz, "datetime", wraps=datetime) as saat:
            saat.now.return_value = cls.simdi
            cikti = Path(tmp) / "ajan2.json"
            if not ajan2_analiz.run_analysis(arsiv, portfoy, cikti, Path(tmp) / "red.json"):
                raise AssertionError("TR61 arşivinden analiz üretilemedi")
            cls.analiz = json.loads(cikti.read_text(encoding="utf-8"))

    def test_43_ilce_onayi_ve_rapor(self):
        sonuc = denetle(self.analiz, self.simdi, self.ham, self.policeler)
        self.assertEqual(sonuc["durum"], "onay", sonuc["gerekce"])
        rapor = raporla(self.analiz, "ajan2.json", self.simdi)
        self.assertIn("**43** bölge kaydı", rapor)
        self.assertIn("Önerilen ortalama TL", rapor)

    def test_birbiriyle_uyumlu_yanlis_risk_ve_prim_reddedilir(self):
        mesaj = copy.deepcopy(self.analiz)
        satir = mesaj["payload"]["output"]["bolge_riskleri"][0]
        satir["risk_skoru"] += 5
        satir["prim_katsayisi"] = round(1 + satir["risk_skoru"] * 0.0085, 2)
        sonuc = denetle(mesaj, self.simdi, self.ham, self.policeler)
        self.assertEqual((sonuc["durum"], sonuc["hedef_ajan"]), ("red", "ajan2"))
        for alan in ("risk_skoru", "prim_katsayisi"):
            self.assertIn(f"payload.output.bolge_riskleri[0].{alan}", sonuc["sorunlu_alanlar"])

    def test_model_etiketi_kaldirilirsa_eski_denetim_kullanilmaz(self):
        mesaj = copy.deepcopy(self.analiz)
        del mesaj["payload"]["output"]["model"]
        sonuc = denetle(mesaj, self.simdi, self.ham, self.policeler)
        self.assertEqual(sonuc["durum"], "red")
        self.assertIn("tr61_girdileri", sonuc["sorunlu_alanlar"])

    def test_yanlis_tl_prim_ve_oneri_reddedilir(self):
        mesaj = copy.deepcopy(self.analiz)
        satir = mesaj["payload"]["output"]["bolge_riskleri"][0]
        satir["ortalama_onerilen_prim_tl"] += 1
        satir["police_onerisi"] = "Farklı öneri"
        sonuc = denetle(mesaj, self.simdi, self.ham, self.policeler)
        self.assertEqual(sonuc["durum"], "red")
        for alan in ("ortalama_onerilen_prim_tl", "police_onerisi"):
            self.assertIn(f"payload.output.bolge_riskleri[0].{alan}", sonuc["sorunlu_alanlar"])
