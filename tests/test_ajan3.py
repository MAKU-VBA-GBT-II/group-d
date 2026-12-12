import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from src.acp_cekirdek import validate_agent_message, validate_rejection_envelope
from src.ajan3_denetim import denetle


ROOT = Path(__file__).resolve().parents[1]
ORNEK = "data/ornek-ajan2.json"
HATALI = "tests/fixtures/ajan3_hatali_girdi.json"
SIMDI = datetime(2026, 12, 2, 16, 0, tzinfo=timezone.utc)
RISK = "payload.output.bolge_riskleri[0]"


class TestAjan3(unittest.TestCase):
    def setUp(self):
        self.mesaj = json.loads((ROOT / ORNEK).read_text(encoding="utf-8"))
        self.cikti = self.mesaj["payload"]["output"]
        self.risk = self.cikti["bolge_riskleri"][0]

    def test_ornek_ortak_sozlesmeye_uyar(self):
        self.assertEqual(validate_agent_message(self.mesaj), [])
        sonuc = denetle(self.mesaj, SIMDI)
        self.assertEqual(validate_rejection_envelope(sonuc), [])
        self.assertEqual(sonuc["durum"], "onay")
        self.assertIsNone(sonuc["hedef_ajan"])
        self.assertEqual(sonuc["sorunlu_alanlar"], [])

    def test_bozuk_kayit_ajan2ye_doner(self):
        mesaj = json.loads((ROOT / HATALI).read_text(encoding="utf-8"))
        sonuc = denetle(mesaj, SIMDI)
        self.assertEqual(validate_rejection_envelope(sonuc), [])
        self.assertEqual(sonuc["durum"], "red")
        self.assertEqual(sonuc["hedef_ajan"], "ajan2")
        self.assertEqual(set(sonuc["sorunlu_alanlar"]), {
            f"{RISK}.{alan}" for alan in ("risk_skoru", "kaynak", "uretim_zamani")
        })

    def test_sayisal_tip_ve_sinirlar(self):
        for deger in (True, "87.4", -1, 101, float("nan"), float("inf")):
            with self.subTest(deger=deger):
                self.risk["risk_skoru"] = deger
                self.assertIn(f"{RISK}.risk_skoru", denetle(self.mesaj, SIMDI)["sorunlu_alanlar"])
        self.risk["risk_skoru"] = 0
        self.risk["prim_katsayisi"] = 0
        self.assertEqual(denetle(self.mesaj, SIMDI)["sorunlu_alanlar"], [f"{RISK}.prim_katsayisi"])

    def test_gercek_tarih_ve_guncellik_siniri(self):
        for deger in ("2026-11-31T00:00:00Z", "2026-12-03T00:00:00Z",
                      "2026-11-17T23:59:59Z", "2026-12-01T00:00:00+03:00"):
            with self.subTest(deger=deger):
                self.risk["uretim_zamani"] = deger
                self.assertIn(f"{RISK}.uretim_zamani", denetle(self.mesaj, SIMDI)["sorunlu_alanlar"])
        self.risk["uretim_zamani"] = (SIMDI - timedelta(days=14)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.assertEqual(denetle(self.mesaj, SIMDI)["durum"], "onay")

    def test_zarf_iz_ve_kayit_tutarliligi(self):
        self.mesaj["envelope"].update(seq=True, run_id="gecersiz", target_agent="cekirdek")
        self.mesaj["payload"]["tool_trace"] = []
        self.mesaj["payload"]["source_ref"]["url"] = ""
        self.cikti["records"] = 1
        self.assertEqual(set(denetle(self.mesaj, SIMDI)["sorunlu_alanlar"]), {
            "envelope.seq", "envelope.run_id", "envelope.target_agent",
            "payload.tool_trace", "payload.source_ref.url", "payload.output.records",
        })

    def test_gercek_akista_kaynak_ve_prim_tutarliligi(self):
        riskler = self.cikti["bolge_riskleri"]
        kaynaklar = [
            {"kayit_id": kaynak.strip(), "il_anahtari": kayit["il_anahtari"]}
            for kayit in riskler for kaynak in kayit["kaynak"].split(",")
        ]
        ajan1 = {
            "envelope": {"source_agent": "ajan1", "run_id": self.mesaj["envelope"]["run_id"]},
            "payload": {"output": {"kayitlar": kaynaklar}},
        }
        self.assertEqual(denetle(self.mesaj, SIMDI, ajan1)["durum"], "onay")

        self.risk["kaynak"] = "BILINMEYEN"
        self.risk["prim_katsayisi"] = 2
        sonuc = denetle(self.mesaj, SIMDI, ajan1)
        self.assertEqual(sonuc["hedef_ajan"], "ajan2")
        self.assertEqual(set(sonuc["sorunlu_alanlar"]), {f"{RISK}.kaynak", f"{RISK}.prim_katsayisi"})

        self.risk["kaynak"] = kaynaklar[-1]["kayit_id"]
        self.assertIn(f"{RISK}.kaynak", denetle(self.mesaj, SIMDI, ajan1)["sorunlu_alanlar"])
        ajan1["envelope"]["run_id"] = "baska-oturum"
        self.assertEqual(denetle(self.mesaj, SIMDI, ajan1)["durum"], "red")

    def test_cli_onayda_rapor_uretir_redde_uretmez(self):
        for red in (False, True):
            with self.subTest(red=red), TemporaryDirectory() as tmp:
                tmp = Path(tmp)
                mesaj = json.loads((ROOT / (HATALI if red else ORNEK)).read_text(encoding="utf-8"))
                # Geçen takvim günleri onay testini bayatlatmasın.
                guncel = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                for kayit in mesaj["payload"]["output"]["bolge_riskleri"]:
                    kayit["uretim_zamani"] = guncel
                girdi = tmp / "girdi.json"
                girdi.write_text(json.dumps(mesaj), encoding="utf-8")
                karar, rapor = tmp / "karar.json", tmp / "rapor.md"
                sonuc = subprocess.run([
                    sys.executable, "-X", "utf8", "src/ajan3_denetim.py", "--input", str(girdi),
                    "--decision", str(karar), "--report", str(rapor),
                ], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
                self.assertEqual(sonuc.returncode, int(red), sonuc.stderr)
                self.assertEqual(rapor.exists(), not red)
                self.assertEqual(json.loads(sonuc.stdout), json.loads(karar.read_text(encoding="utf-8")))
                if not red:
                    self.assertIn("KAHRAMANMARAS", rapor.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
