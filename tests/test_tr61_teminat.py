"""TR61 v3 teminat kararı: artır / koru / azalt (#110)."""
import json
import unittest
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from src import ajan2_analiz
from src.ajan2_teminat import decide
from src.ajan2_tr61 import PolicyValidationError
from src.ajan2_tr61_v3 import DEFAULT_PORTFOLIO, analyze_v3, read_policies
from src.simulasyon import il_anahtari_uret

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / "data/ajan1/tr61/tr61-deprem-arsivi-task-result.json"
MEDIANS = {"DASK": 1000, "Konut": 1000, "İş Yeri": 1000}


def policy(kind="Konut", age=20, amount=1000, cover="Evet"):
    return dict(police_id="P", police_turu=kind, bina_yasi=str(age), teminat_tutari=str(amount), deprem_teminati=cover)


class CoverageDecisionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = json.loads(ARCHIVE.read_text(encoding="utf-8"))
        cls.hazards = cls.raw["payload"]["output"]["ilce_tehlike_ozeti"]
        cls.policies = read_policies(DEFAULT_PORTFOLIO)
        cls.rows, _, cls.decisions, cls.summary = analyze_v3(cls.hazards, cls.policies)

    def test_direction_depends_on_district_risk(self):
        # Aynı poliçe, yalnızca ilçe katsayısı farklı.
        for kind in ("Konut", "İş Yeri"):
            old_low = policy(kind, age=30, amount=1000)
            new_high = policy(kind, age=20, amount=1500)
            self.assertEqual([decide(old_low, k, MEDIANS)["karar"] for k in (0.69, 1.0, 1.26)], ["koru", "koru", "artır"])
            self.assertEqual([decide(new_high, k, MEDIANS)["karar"] for k in (0.69, 1.0, 1.26)], ["azalt", "koru", "koru"])

    def test_boundaries(self):
        cases = ((0.94, "risk", -1), (0.95, "risk", 0), (1.05, "risk", 0), (1.06, "risk", 1))
        for coefficient, field, expected in cases:
            self.assertEqual(decide(policy(), coefficient, MEDIANS)["puanlar"][field], expected)
        for age, expected in ((10, -1), (11, 0), (24, 0), (25, 1)):
            self.assertEqual(decide(policy(age=age), 1, MEDIANS)["puanlar"]["bina_yasi"], expected)
        # Karşılaştırma yayımlanan, iki ondalıklı oranla yapılır.
        for amount, expected in ((740, -1), (746, 0), (750, 0), (1250, 0), (1254, 0), (1260, 1)):
            self.assertEqual(decide(policy(amount=amount), 1, MEDIANS)["puanlar"]["teminat"], expected)

    def test_missing_cover_wins_even_in_low_risk(self):
        for kind in ("Konut", "İş Yeri"):
            row = decide(policy(kind, age=4, amount=2000, cover="Hayır"), 0.69, MEDIANS)
            self.assertEqual((row["karar"], row["neden"]), ("artır", "deprem-teminati-yok"))
            self.assertIn("deprem teminatı yok", row["gerekce"])

    def test_dask_is_never_reduced(self):
        row = decide(policy("DASK", age=1, amount=5000), 0.69, MEDIANS)
        self.assertEqual((row["karar"], row["neden"], row["puanlar"]["toplam"]), ("koru", "dask-azaltilmaz", -3))
        self.assertNotIn("azalt", {d["karar"] for d in self.decisions if d["police_turu"] == "DASK"})

    def test_all_score_combinations(self):
        for risk, k in ((-1, 0.8), (0, 1.0), (1, 1.2)):
            for building, age in ((-1, 5), (0, 15), (1, 30)):
                for level, amount in ((-1, 500), (0, 1000), (1, 1500)):
                    total = risk + building - level
                    expected = "artır" if total >= 2 else "azalt" if total <= -2 else "koru"
                    self.assertEqual(decide(policy(age=age, amount=amount), k, MEDIANS)["karar"], expected)
                    if risk == 1:
                        self.assertNotEqual(expected, "azalt")
                    if risk == -1:
                        self.assertNotEqual(expected, "artır")

    def test_vehicle_policies_get_no_earthquake_decision(self):
        self.assertIsNone(decide(policy("Trafik", age="", cover="Hayır"), 1.26, MEDIANS))
        for cover, word in (("Evet", "var"), ("Hayır", "yok")):
            row = decide(policy("Kasko", age="", cover=cover), 1.26, MEDIANS)
            self.assertIsNone(row["karar"])
            self.assertIn(f"deprem teminatı {word}", row["gerekce"])
        kinds = Counter(p["police_turu"] for p in self.policies)
        listed = Counter(d["police_turu"] for d in self.decisions)
        self.assertNotIn("Trafik", listed)
        self.assertEqual(self.summary["trafik_kapsam_disi"], kinds["Trafik"])
        self.assertEqual(sum(listed.values()), len(self.policies) - kinds["Trafik"])

    def test_example_portfolio_has_all_three_with_reasons(self):
        counts = Counter(d["karar"] for d in self.decisions)
        self.assertEqual((self.summary["artir"], self.summary["koru"], self.summary["azalt"]), (42, 92, 13))
        self.assertEqual((counts["artır"], counts["koru"], counts["azalt"]), (42, 92, 13))
        self.assertTrue(all(d["gerekce"] and d["neden"] for d in self.decisions))
        gazipasa = next(d for d in self.decisions if d["police_id"] == "POL-00042")
        self.assertEqual((gazipasa["girdiler"]["prim_katsayisi"], gazipasa["karar"]), (0.69, "artır"))

    def test_single_district_keeps_its_decisions(self):
        for key in sorted({(d["il_anahtari"], d["ilce_anahtari"]) for d in self.decisions}):
            with self.subTest(ilce=key):
                rows = [p for p in self.policies if (p["il_anahtari"], il_anahtari_uret(p["ilce"])) == key]
                _, _, decisions, summary = analyze_v3(self.hazards, rows, allow_subset=True)
                self.assertEqual(decisions, [d for d in self.decisions if (d["il_anahtari"], d["ilce_anahtari"]) == key])
                self.assertEqual(summary["tur_medyanlari"], self.summary["tur_medyanlari"])

    def test_invalid_coverage_is_rejected(self):
        for changes in ({"teminat_tutari": "0"}, {"teminat_tutari": "-5"}, {"teminat_tutari": "nan"},
                        {"teminat_tutari": ""}, {"deprem_teminati": ""}, {"deprem_teminati": "evet"}):
            rows = [dict(p, **changes) if p["police_id"] == "POL-00042" else p for p in self.policies]
            with self.subTest(changes), self.assertRaises(PolicyValidationError):
                analyze_v3(self.hazards, rows)
        with self.assertRaises(PolicyValidationError):
            decide(policy("DASK", cover="Hayır"), 1, MEDIANS)

    def test_message_carries_decisions(self):
        now = datetime.fromisoformat(self.raw["payload"]["source_ref"]["fetched_at"].replace("Z", "+00:00"))
        now = now.replace(microsecond=0) + timedelta(days=1)
        with TemporaryDirectory() as tmp, patch.object(ajan2_analiz, "datetime", wraps=datetime) as clock:
            clock.now.return_value = now
            out = Path(tmp) / "a2.json"
            self.assertTrue(ajan2_analiz.run_analysis(ARCHIVE, DEFAULT_PORTFOLIO, out, Path(tmp) / "red.json", tr61_v3=True))
            output = json.loads(out.read_text(encoding="utf-8"))["payload"]["output"]
        self.assertEqual(output["teminat_kararlari"], self.decisions)
        self.assertEqual(output["teminat_ozeti"], self.summary)


if __name__ == "__main__":
    unittest.main()
