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
