import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from simulasyon import police_uret
from ajan2_tr61 import district_scores, WEIGHTS


class TestTR61Risk(unittest.TestCase):
    def setUp(self):
        self.hazards = json.loads((ROOT / "data/ajan1/tr61/tr61-ilce-tehlike.json").read_text(encoding="utf-8"))["ilceler"]
        self.policies = police_uret(tr61=True)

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
        from simulasyon import csv_yaz
        with tempfile.TemporaryDirectory() as tmp:
            portfolio = Path(tmp) / "policeler-tr61.csv"
            result = Path(tmp) / "analiz.json"
            red = Path(tmp) / "red.json"
            csv_yaz(self.policies, str(portfolio))
            with portfolio.open(encoding="utf-8", newline="") as f:
                self.assertEqual(len(list(csv.DictReader(f))), 250)
            ok = run_tr61(data, str(archive), str(portfolio), str(result), str(red),
                          datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
            self.assertTrue(ok, red.read_text(encoding="utf-8") if red.exists() else "TR61 failed")
            packet = json.loads(result.read_text(encoding="utf-8"))
            self.assertEqual(packet["payload"]["output"]["records"], 43)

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
