"""TR61 v3: fiyatsız çıktı ve 43 ilçe ortalaması 1 olan katsayı (#112)."""
import csv
import json
import math
import random
import subprocess
import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from src import ajan2_analiz
from src.ajan2_tr61 import PolicyValidationError
from src.ajan2_tr61_v3 import HAZARD_WEIGHTS, MODEL, SCALE, analyze_v3, district_scores_v3, read_policies
from src.simulasyon import il_anahtari_uret

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / "data/ajan1/tr61/tr61-deprem-arsivi-task-result.json"
PORTFOLIO = ROOT / "data/policeler-tr61.csv"


def district(row):
    return il_anahtari_uret(row["il"]), il_anahtari_uret(row["ilce"])


def by_district(results):
    return {(r["il_anahtari"], r["ilce_anahtari"]): r for r in results}


def all_keys(value):
    if isinstance(value, dict):
        for k, v in value.items():
            yield k
            yield from all_keys(v)
    elif isinstance(value, list):
        for v in value:
            yield from all_keys(v)


class TR61V3Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = json.loads(ARCHIVE.read_text(encoding="utf-8"))
        cls.hazards = cls.raw["payload"]["output"]["ilce_tehlike_ozeti"]
        cls.policies = read_policies(PORTFOLIO)
        cls.full, cls.reference = district_scores_v3(cls.hazards, cls.policies)
        # Binaları eskitilmiş, teminatları farklı bir kullanıcı portföyü.
        cls.custom = [dict(p, police_id="K-" + p["police_id"],
                           bina_yasi="60" if p["bina_yasi"] and p["il_anahtari"] == "BURDUR" else p["bina_yasi"])
                      for p in cls.policies]

    def test_mean_is_one_and_both_sides_exist(self):
        risks = [r["risk_skoru"] for r in self.reference["ilce_riskleri"]]
        mean = self.reference["ortalama_risk"]
        self.assertEqual((len(self.full), len(risks), self.reference["ilce_sayisi"]), (43, 43, 43))
        self.assertAlmostEqual(math.fsum(r / mean for r in risks) / 43, 1, delta=1e-12)
        coefficients = [r["prim_katsayisi"] for r in self.full]
        self.assertAlmostEqual(math.fsum(coefficients) / 43, 1, delta=0.01)
        self.assertLess(min(coefficients), 1)
        self.assertGreater(max(coefficients), 1)
        for row in self.full:
            self.assertEqual(row["prim_katsayisi"], round(row["risk_skoru"] / mean, 2))

    def test_issue_examples(self):
        # Issue #121: AFAD geçmiş deprem kayıtları eklendikten sonraki güncel 43 ilçe ortalaması ve örnek değerler
        self.assertAlmostEqual(self.reference["ortalama_risk"], 49.57, places=2)
        rows = by_district(self.full)
        for key, expected in {("ANTALYA", "GAZIPASA"): (36.2, 0.73), ("ANTALYA", "ALANYA"): (42.5, 0.86),
                              ("ISPARTA", "MERKEZ"): (50.5, 1.02), ("BURDUR", "GOLHISAR"): (60.1, 1.21),
                              ("BURDUR", "MERKEZ"): (63.8, 1.29)}.items():
            self.assertEqual((rows[key]["risk_skoru"], rows[key]["prim_katsayisi"]), expected)
        coefficients = [r["prim_katsayisi"] for r in self.full]
        self.assertEqual((sum(c < 1 for c in coefficients), sum(c > 1 for c in coefficients)), (19, 23))

    def test_risk_uses_only_hazard_and_population(self):
        self.assertAlmostEqual(SCALE * sum(HAZARD_WEIGHTS.values()), 100)
        for row in self.full:
            self.assertEqual(set(row["bilesenler"]), set(HAZARD_WEIGHTS))
            self.assertFalse({"age", "branch"} & set(row["bilesenler"]))
            self.assertFalse({"age", "branch"} & {n["bilesen"] for n in row["risk_nedenleri"]})
            raw = SCALE * sum(HAZARD_WEIGHTS[k] * v for k, v in row["bilesenler"].items())
            self.assertAlmostEqual(row["risk_skoru"], 0.9 * raw + row["nufus"]["risk_katkisi"], delta=0.051)

    def test_policy_file_does_not_change_coefficients(self):
        changed = [dict(p, bina_yasi="1", police_turu="Konut", teminat_tutari="5", deprem_teminati="Evet")
                   for p in self.policies]
        for portfolio in (self.custom, changed):
            result, reference = district_scores_v3(self.hazards, portfolio)
            self.assertEqual(reference, self.reference)
            for field in ("risk_skoru", "prim_katsayisi", "risk_nedenleri"):
                self.assertEqual([r[field] for r in result], [r[field] for r in self.full])

    def test_every_single_district_keeps_its_coefficient(self):
        for key, expected in by_district(self.full).items():
            with self.subTest(ilce=key):
                rows = [p for p in self.policies if district(p) == key]
                result, reference = district_scores_v3(self.hazards, rows, allow_subset=True)
                self.assertEqual(result, [expected])
                self.assertEqual(reference["ortalama_risk"], self.reference["ortalama_risk"])
                self.assertEqual(len(reference["ilce_riskleri"]), 43)
                self.assertEqual([r["portfoy"] for r in reference["ilce_riskleri"]].count("secili"), 1)

    def test_filtered_custom_portfolio(self):
        custom = [dict(p, teminat_tutari=str(float(p["teminat_tutari"]) * 3) if p["il_anahtari"] == "BURDUR"
                       else p["teminat_tutari"]) for p in self.custom]
        full, reference, decisions, summary = analyze_v3(self.hazards, custom)
        for key in (("ANTALYA", "ALANYA"), ("BURDUR", "MERKEZ")):
            rows = [p for p in custom if district(p) == key]
            result, filtered, own, totals = analyze_v3(self.hazards, rows, allow_subset=True, reference_policies=custom)
            self.assertEqual(result, [by_district(full)[key]])
            self.assertEqual(filtered["ortalama_risk"], reference["ortalama_risk"])
            self.assertEqual(own, [d for d in decisions if (d["il_anahtari"], d["ilce_anahtari"]) == key])
            self.assertEqual(totals["tur_medyanlari"], summary["tur_medyanlari"])
        # Süzülmemiş CSV verilmezse katsayı değişmez, teminat medyanı kayar. Sözleşme bu yüzden onu zorunlu tutar.
        result, _, _, shifted = analyze_v3(self.hazards, rows, allow_subset=True)
        self.assertEqual(result, [by_district(full)[key]])
        self.assertNotEqual(shifted["tur_medyanlari"], summary["tur_medyanlari"])

    def test_partial_custom_portfolio_is_completed(self):
        rows = [p for p in self.custom if p["il_anahtari"] == "BURDUR"]
        result, reference = district_scores_v3(self.hazards, rows, allow_subset=True)
        origins = [r["portfoy"] for r in reference["ilce_riskleri"]]
        self.assertEqual((origins.count("secili"), origins.count("varsayilan")), (len(result), 43 - len(result)))
        mean = reference["ortalama_risk"]
        self.assertAlmostEqual(math.fsum(r["risk_skoru"] / mean for r in reference["ilce_riskleri"]) / 43, 1, delta=1e-12)

    def test_reference_must_contain_selection(self):
        rows = [p for p in self.custom if district(p) == ("ANTALYA", "ALANYA")]
        for reference in ([p for p in self.custom if district(p) != ("ANTALYA", "ALANYA")],
                          [p for p in self.custom if p["police_id"] != rows[0]["police_id"]]):
            with self.assertRaises(PolicyValidationError):
                district_scores_v3(self.hazards, rows, allow_subset=True, reference_policies=reference)

    def test_changed_row_with_same_id_is_rejected(self):
        rows = [p for p in self.custom if district(p) == ("ANTALYA", "ALANYA")]
        target = next(i for i, p in enumerate(rows) if p["bina_yasi"])

        def score(selection):
            return district_scores_v3(self.hazards, selection, allow_subset=True, reference_policies=self.custom)
        expected = score(rows)
        self.assertEqual(score(list(reversed(rows)))[1], expected[1])
        for field in rows[target]:
            if field in ("police_id", "il", "ilce", "il_anahtari"):
                continue
            value = {"police_turu": "Trafik", "bina_yasi": "59"}.get(field, "değişti")
            changed = [dict(p, **({field: value} if i == target else {})) for i, p in enumerate(rows)]
            with self.subTest(alan=field), self.assertRaisesRegex(PolicyValidationError, "uyuşmuyor"):
                score(changed)

    def test_row_order_does_not_matter(self):
        rows = list(self.policies)
        random.Random(7).shuffle(rows)
        result, reference = district_scores_v3(list(reversed(self.hazards)), rows)
        self.assertEqual(reference, self.reference)
        self.assertEqual([r["prim_katsayisi"] for r in result], [r["prim_katsayisi"] for r in self.full])

    def test_missing_district_needs_subset_flag(self):
        with self.assertRaises(PolicyValidationError):
            district_scores_v3(self.hazards, self.policies[:1])

    def write_csv(self, path, premium):
        fields = [f for f in self.policies[0] if f != "prim_tutari"] + (["prim_tutari"] if premium is not None else [])
        with path.open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fields)
            writer.writeheader()
            writer.writerows(dict(p, **({"prim_tutari": premium} if premium is not None else {})) for p in self.policies)

    def test_pipeline_has_no_price_and_ignores_premium_column(self):
        now = datetime.fromisoformat(self.raw["payload"]["source_ref"]["fetched_at"].replace("Z", "+00:00"))
        now = now.replace(microsecond=0) + timedelta(days=1)
        outputs = []
        with TemporaryDirectory() as tmp, patch.object(ajan2_analiz, "datetime", wraps=datetime) as clock:
            clock.now.return_value = now
            for premium in (None, "123.45", "bozuk"):
                portfolio, out, red = (Path(tmp) / n for n in ("p.csv", "a2.json", "red.json"))
                self.write_csv(portfolio, premium)
                self.assertTrue(ajan2_analiz.run_analysis(ARCHIVE, portfolio, out, red, tr61_v3=True), premium)
                self.assertFalse(red.exists())
                outputs.append(json.loads(out.read_text(encoding="utf-8"))["payload"]["output"])
        self.assertEqual(outputs[0], outputs[1])
        self.assertEqual(outputs[0], outputs[2])
        output = outputs[0]
        self.assertEqual((output["model"], output["records"]), (MODEL, 43))
        self.assertEqual(output["katsayi_referansi"]["varsayilan_data_ref"], "data/policeler-tr61.csv")
        self.assertIsNone(output["katsayi_referansi"]["yuklenen_data_ref"])
        keys = set(all_keys(output))
        self.assertFalse({k for k in keys if k.endswith("_tl")} | (keys & {"prim_tutari", "prim_toplama_kurali"}))

    def test_cli_rejects_mixed_flags(self):
        for flags in (["--tr61-v2", "--tr61-v3"], ["--referans-policeler", "x.csv"]):
            result = subprocess.run([sys.executable, "src/ajan2_analiz.py", *flags], cwd=ROOT, capture_output=True)
            self.assertEqual(result.returncode, 2)


if __name__ == "__main__":
    unittest.main()
