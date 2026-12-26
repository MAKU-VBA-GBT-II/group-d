import csv
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from ajan2_tr61 import district_scores, WEIGHTS

LEGACY_PORTFOLIO = ROOT / "tests/fixtures/policeler-tr61-v2-legacy.csv"


class TestTR61Risk(unittest.TestCase):
    def setUp(self):
        self.hazards = json.loads((ROOT / "data/ajan1/tr61/tr61-ilce-tehlike.json").read_text(encoding="utf-8"))["ilceler"]
        with LEGACY_PORTFOLIO.open(encoding="utf-8-sig", newline="") as f:
            self.policies = list(csv.DictReader(f))

    def test_real_snapshot(self):
        results = district_scores(self.hazards, self.policies)
        self.assertEqual(len(results), 43)
        self.assertEqual(sum(r["police_sayisi"] for r in results), 250)
        self.assertEqual(sum(WEIGHTS.values()), 100)
        for r in results:
            self.assertTrue(20 <= r["risk_skoru"] <= 95)
            self.assertEqual(r["prim_katsayisi"], round(1 + .0085 * r["risk_skoru"], 2))

    def test_missing_hazard(self):
        with self.assertRaises(ValueError):
            district_scores(self.hazards[:-1], self.policies)

    def test_duplicate_policy(self):
        with self.assertRaises(ValueError):
            district_scores(self.hazards, self.policies + self.policies[:1])

    def test_missing_pga(self):
        self.hazards[0]["pga_475_g"] = None
        with self.assertRaises(ValueError):
            district_scores(self.hazards, self.policies)


    def test_real_archive_pipeline(self):
        import tempfile
        import csv
        from datetime import datetime, timezone
        from ajan2_analiz import run_tr61
        archive = ROOT / "data/ajan1/tr61/tr61-deprem-arsivi-task-result.json"
        data = json.loads(archive.read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as tmp:
            portfolio = LEGACY_PORTFOLIO
            result = Path(tmp) / "analiz.json"
            red = Path(tmp) / "red.json"
            with portfolio.open(encoding="utf-8", newline="") as f:
                self.assertEqual(len(list(csv.DictReader(f))), 250)
            ok = run_tr61(data, str(archive), str(portfolio), str(result), str(red),
                          datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
            self.assertTrue(ok, red.read_text(encoding="utf-8") if red.exists() else "TR61 failed")
            packet = json.loads(result.read_text(encoding="utf-8"))
            output = packet["payload"]["output"]
            self.assertEqual(output["records"], 43)
            expected = district_scores(self.hazards, self.policies)
            by_key = {(r["il_anahtari"], r["ilce_anahtari"]): r for r in expected}
            self.assertEqual(len(output["bolge_riskleri"]), 43)
            for row in output["bolge_riskleri"]:
                reference = by_key.pop((row["il_anahtari"], row["ilce_anahtari"]))
                for field in ("risk_skoru", "prim_katsayisi", "police_sayisi",
                              "ortalama_mevcut_prim_tl", "ortalama_onerilen_prim_tl",
                              "police_onerisi"):
                    self.assertEqual(row[field], reference[field])
            self.assertFalse(by_key)

    def test_explicit_subset(self):
        subset = self.policies[:1]
        with self.assertRaises(ValueError):
            district_scores(self.hazards, subset)
        results = district_scores(self.hazards, subset, allow_subset=True)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["police_sayisi"], 1)
        with self.assertRaises(ValueError):
            district_scores(self.hazards, [], allow_subset=True)

    def test_blank_policy_id(self):
        self.policies[0]["police_id"] = " "
        with self.assertRaises(ValueError):
            district_scores(self.hazards, self.policies)

    def test_invalid_policy_fields(self):
        from ajan2_tr61 import PolicyValidationError
        for field in ("il", "ilce", "il_anahtari", "police_turu"):
            rows = [dict(p) for p in self.policies]
            rows[0][field] = ""
            with self.assertRaises(PolicyValidationError):
                district_scores(self.hazards, rows)
        rows = [dict(p) for p in self.policies]
        rows[0]["police_turu"] = "DASK"
        rows[0]["bina_yasi"] = "nan"
        with self.assertRaises(PolicyValidationError):
            district_scores(self.hazards, rows)

    def test_policy_error_target(self):
        import tempfile
        from ajan2_analiz import run_tr61
        from datetime import datetime, timezone
        archive = ROOT / "data/ajan1/tr61/tr61-deprem-arsivi-task-result.json"
        data = json.loads(archive.read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as tmp:
            portfolio = Path(tmp) / "invalid.csv"
            portfolio.write_text("police_id,il\nP1,Burdur\n", encoding="utf-8")
            red = Path(tmp) / "red.json"
            self.assertFalse(run_tr61(data, str(archive), str(portfolio), str(Path(tmp)/"out.json"), str(red),
                                      datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")))
            self.assertEqual(json.loads(red.read_text(encoding="utf-8"))["hedef_ajan"], "ajan2")

    def test_sensitivity(self):
        from ajan2_tr61 import sensitivity_report
        results = district_scores(self.hazards, self.policies)
        scenarios = sensitivity_report(results)
        self.assertEqual(len(scenarios), 20)
        for scenario in scenarios:
            self.assertEqual(len(scenario["districts"]), 43)
            self.assertTrue(all(20 <= d["risk"] <= 95 for d in scenario["districts"]))
        print("TR61_SENSITIVITY", json.dumps([{k:v for k,v in x.items() if k != "districts"} for x in scenarios]))

    def test_tl_premium_and_recommendation(self):
        from ajan2_tr61 import PolicyValidationError
        rows = [dict(self.policies[0], prim_tutari=1000)]
        result = district_scores(self.hazards, rows, allow_subset=True)[0]
        self.assertEqual(result["ortalama_mevcut_prim_tl"], 1000)
        self.assertAlmostEqual(result["ortalama_onerilen_prim_tl"], 1000 * result["prim_katsayisi"])
        self.assertTrue(result["police_onerisi"])
        for invalid in ("", "nan", -1):
            rows[0]["prim_tutari"] = invalid
            with self.assertRaises(PolicyValidationError):
                district_scores(self.hazards, rows, allow_subset=True)


    def test_multi_policy_premium_uses_unrounded_mean(self):
        rows = [dict(self.policies[0], police_id=f"TEST-{i}", prim_tutari=amount)
                for i, amount in enumerate((1000.01, 2000.02, 4000.04))]
        result = district_scores(self.hazards, rows, allow_subset=True)[0]
        mean = (1000.01 + 2000.02 + 4000.04) / 3
        self.assertEqual(result["police_sayisi"], 3)
        self.assertEqual(result["ortalama_mevcut_prim_tl"], round(mean, 2))
        self.assertEqual(result["ortalama_onerilen_prim_tl"],
                         round(mean * result["prim_katsayisi"], 2))

    def test_recommendation_thresholds(self):
        # Controlled unit-test fixture, not observed seismic data.
        from simulasyon import il_anahtari_uret
        row = dict(self.policies[0], police_turu="DASK", bina_yasi=0)
        target = next(h for h in self.hazards
                      if h["il_anahtari"] == row["il_anahtari"]
                      and h["ilce_anahtari"] == il_anahtari_uret(row["ilce"]))
        target.update(deprem_sayisi=1000, son_10_yil_deprem_sayisi=1000,
                      fay_sayisi_25km=20, maks_buyukluk=8, ort_buyukluk=0,
                      ort_derinlik_km=70, toplam_sismik_enerji_log10=8)
        for risk, fault, pga, recommendation in (
            (39.9, 0.5, 0, "Mevcut teminatlar düzenli olarak gözden geçirilsin"),
            (40.0, 0, 0, "Deprem teminatı ve mevcut limitler gözden geçirilsin"),
            (64.9, 0, 24.9 * 0.8 / 30, "Deprem teminatı ve mevcut limitler gözden geçirilsin"),
            (65.0, 0, 25 * 0.8 / 30, "Deprem teminatı ve bina dayanımı öncelikli incelensin"),
        ):
            with self.subTest(risk=risk):
                target.update(en_yakin_fay_km=fault, pga_475_g=pga)
                result = district_scores(self.hazards, [row], allow_subset=True)[0]
                self.assertEqual(result["risk_skoru"], risk)
                self.assertEqual(result["police_onerisi"], recommendation)
