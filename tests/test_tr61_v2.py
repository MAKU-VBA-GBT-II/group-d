import csv
import json
import math
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from src import ajan2_analiz
from src.ajan2_tr61 import WEIGHTS
from src.ajan2_tr61_v2 import load_population, district_scores_v2, branch_summary, DEFAULT_POPULATION, PREMIUM_RULE

ROOT = Path(__file__).resolve().parents[1]

class TR61V2Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.archive = ROOT / "data/ajan1/tr61/tr61-deprem-arsivi-task-result.json"
        cls.raw = json.loads(cls.archive.read_text(encoding="utf-8"))
        cls.hazards = cls.raw["payload"]["output"]["ilce_tehlike_ozeti"]
        cls.portfolio = ROOT / "tests/fixtures/policeler-tr61-v2-legacy.csv"
        with cls.portfolio.open(encoding="utf-8-sig", newline="") as f:
            cls.policies = list(csv.DictReader(f))

    def test_population_coverage(self):
        p = load_population()
        self.assertEqual(len(p),43)
        self.assertEqual(sum(p.values()),3500206)
        self.assertEqual(max(p.values()),649102)

    def test_population_invalid(self):
        lines = DEFAULT_POPULATION.read_text(encoding="utf-8").splitlines()
        for invalid in (lines[:-1], lines+[lines[1]], [lines[0],lines[1].replace(",2025,",",2024,")]+lines[2:]):
            with TemporaryDirectory() as tmp:
                path = Path(tmp)/"population.csv"
                path.write_text("\n".join(invalid)+"\n",encoding="utf-8")
                with self.assertRaises(ValueError):
                    load_population(path)

    def test_full_formula(self):
        result = district_scores_v2(self.hazards,self.policies)
        self.assertEqual(len(result),43)
        self.assertEqual(sum(r["police_sayisi"] for r in result),250)
        for r in result:
            n = r["nufus"]
            self.assertAlmostEqual(n["normalize_deger"],math.log1p(n["deger"])/math.log1p(649102))
            self.assertAlmostEqual(n["risk_katkisi"],10*n["normalize_deger"])
            raw = sum(WEIGHTS[k]*v for k,v in r["bilesenler"].items())
            self.assertEqual(r["risk_skoru"],round(max(20,min(95,.9*raw+n["risk_katkisi"])),1))
            self.assertEqual(r["prim_katsayisi"],round(1+r["risk_skoru"]*.0085,2))

    def test_branch_empty_and_unrounded_mean(self):
        rows = [{"police_turu":"DASK","prim_tutari":x} for x in (1000.01,2000.02,4000.04)]
        d = branch_summary(rows,"DASK",40,1.34)
        self.assertEqual(d["police_sayisi"],3)
        self.assertEqual(d["ortalama_onerilen_prim_tl"],round(sum(x["prim_tutari"] for x in rows)/3*1.34,2))
        self.assertEqual(branch_summary(rows,"Konut",40,1.34),dict(police_sayisi=0,ortalama_mevcut_prim_tl=None,ortalama_onerilen_prim_tl=None,police_onerisi=None))
        for b in ("DASK","Konut"):
            p=[{"police_turu":b,"prim_tutari":1000}]
            self.assertEqual(len({branch_summary(p,b,r,1.34)["police_onerisi"] for r in (39.9,40,65)}),3)

    def test_subset_uses_full_population_denominator(self):
        row = self.policies[0]
        result = district_scores_v2(self.hazards,[row],allow_subset=True)
        self.assertEqual(len(result),1)
        n=result[0]["nufus"]
        self.assertAlmostEqual(n["normalize_deger"],math.log1p(n["deger"])/math.log1p(649102))

    def test_archive_pipeline(self):
        now=datetime.fromisoformat(self.raw["payload"]["source_ref"]["fetched_at"].replace("Z","+00:00")).replace(microsecond=0)+timedelta(days=1)
        with TemporaryDirectory() as tmp, patch.object(ajan2_analiz,"datetime",wraps=datetime) as clock:
            clock.now.return_value=now
            out=Path(tmp)/"out.json"
            red=Path(tmp)/"red.json"
            self.assertTrue(ajan2_analiz.run_analysis(self.archive,self.portfolio,out,red,tr61_v2=True))
            output=json.loads(out.read_text(encoding="utf-8"))["payload"]["output"]
            self.assertEqual(output["model"],"tr61-v2-taslak")
            self.assertEqual(output["prim_toplama_kurali"],PREMIUM_RULE)
            self.assertEqual(output["records"],43)
            self.assertTrue(all("branslar" in r and "nufus" in r for r in output["bolge_riskleri"]))
            print("TR61_V2_EXAMPLE",json.dumps(next(r for r in output["bolge_riskleri"] if r["il_anahtari"]=="ANTALYA" and r["ilce_anahtari"]=="ALANYA"),ensure_ascii=False))

    def test_22_scenarios(self):
        from src.ajan2_tr61_v2 import sensitivity_report_v2
        rows = district_scores_v2(self.hazards, self.policies)
        scenarios = sensitivity_report_v2(rows)
        self.assertEqual(len(scenarios), 22)
        self.assertEqual(sum(len(s["districts"]) for s in scenarios), 946)
        self.assertEqual(max(s["max_abs_delta"] for s in scenarios), 1.8)
        for s in scenarios:
            if s["component"] == "nufus":
                self.assertIn(s["max_abs_delta"], (1.0, 1.1))
                for row, district in zip(sorted(rows, key=lambda r: (r["il_anahtari"], r["ilce_anahtari"])),
                                         s["districts"]):
                    raw = sum(WEIGHTS[k] * v for k, v in row["bilesenler"].items())
                    w = 10 * s["factor"]
                    expected = (90 * raw + 100 * w * row["nufus"]["normalize_deger"]) / (90 + w)
                    self.assertEqual(district["risk"], round(max(20, min(95, expected)), 1))

    def test_v2_review_and_report(self):
        from src.ajan3_denetim import denetle, raporla
        from src.tr61_rapor import extract_tr61_display_bundle, generate_tr61_district_pdf
        now = datetime.fromisoformat(self.raw["payload"]["source_ref"]["fetched_at"].replace("Z", "+00:00"))
        now = now.replace(microsecond=0) + timedelta(days=1)
        with TemporaryDirectory() as tmp, patch.object(ajan2_analiz, "datetime", wraps=datetime) as clock:
            clock.now.return_value = now
            path = Path(tmp) / "a2.json"
            self.assertTrue(ajan2_analiz.run_analysis(self.archive, self.portfolio, path, tr61_v2=True))
            msg = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(denetle(msg, now, self.raw, self.policies)["durum"], "onay")
            self.assertIn("tr61-v2-taslak", raporla(msg, "a2.json", now))
            record = dict(status="approved", run_id=msg["envelope"]["run_id"], ajan1_artifact_path=str(self.archive), ajan2_artifact_path=str(path))
            bundle = extract_tr61_display_bundle(record, ROOT)
            self.assertEqual(len(bundle["rows"]), 43)
            details = [r["v2_ozet"] for r in bundle["rows"]]
            self.assertEqual(sum(d["2025 nüfusu"] for d in details), 3500206)
            self.assertIn("Veri yok", [d["DASK öneri"] for d in details])
            self.assertTrue(generate_tr61_district_pdf(bundle).startswith(b"%PDF-"))
            self.assertIsNone(extract_tr61_display_bundle(dict(record, status="rejected"), ROOT))
            self.assertIsNone(extract_tr61_display_bundle(dict(record, run_id="other"), ROOT))
            row = msg["payload"]["output"]["bolge_riskleri"][0]
            for group, key in [(row["nufus"], "deger"), (row["nufus"], "risk_katkisi"),
                               (row["branslar"]["dask"], "police_sayisi"),
                               (row["branslar"]["konut"], "ortalama_onerilen_prim_tl")]:
                value = group[key]
                group[key] = 12345678
                self.assertEqual(denetle(msg, now, self.raw, self.policies)["durum"], "red")
                group[key] = value

    def test_v2_prompt(self):
        from src.acp_zincir import _build_ajan2_prompt
        args = ("TR61", "in.json", "out.json", "red.json")
        self.assertIn("--allow-subset --tr61-v2", _build_ajan2_prompt(
            *args, source="tr61-arsiv", allow_subset=True, tr61_v2=True))
        self.assertNotIn("--tr61-v2", _build_ajan2_prompt(*args, source="tr61-arsiv"))

    def test_v2_markdown_matches_screen_and_pdf(self):
        from src.ajan3_denetim import raporla
        from src.tr61_rapor import v2_ozet

        rows = district_scores_v2(self.hazards, self.policies)
        output = {"model": rows[0]["model"], "kapsam": "tam-tr61", "bolge_riskleri": rows}
        msg = {"envelope": {"msg_id": "test"}, "payload": {"status": "success", "output": output}}
        report = raporla(msg, "a2.json", datetime(2026, 12, 23))
        self.assertIn(rows[0]["nufus"]["kaynak_url"], report)
        self.assertIn("ADNKS 2025", report)
        self.assertEqual(report.count(" | DASK | "), 43)
        self.assertEqual(report.count(" | Konut | "), 43)
        for row in rows:
            fields = v2_ozet(row)
            prefix = (f'| {row["il_anahtari"]} / {row["ilce"]} | {fields["2025 nüfusu"]} | '
                      f'{fields["Nüfus katkısı (puan)"]:.3f} | ')
            for name in ("DASK", "Konut"):
                values = [fields[name + suffix] for suffix in (" adet", " mevcut TL", " önerilen TL", " öneri")]
                cells = [f"{v:.2f}" if isinstance(v, float) else str(v) for v in values]
                self.assertIn(prefix + name + " | " + " | ".join(cells) + " |", report)
        self.assertIn(" | 0 | Veri yok | Veri yok | Veri yok |", report)
        self.assertNotIn(rows[0]["police_idleri"][0], report)

    def load_run(self, name):
        run = ROOT / "runs" / name
        source, message = (json.loads((run / f"tur_0_ajan{n}.json").read_text(encoding="utf-8")) for n in (1, 2))
        stamp = message["envelope"]["created_at"]
        now = datetime.fromisoformat(stamp.replace("Z", "+00:00")) + timedelta(minutes=1)
        return source, message, now

    def boundary_rows(self, message):
        """İki toplama kuralının bir kuruş ayrıştığı ilçeler."""
        rows = {(r["il_anahtari"], r["ilce_anahtari"]): r for r in message["payload"]["output"]["bolge_riskleri"]}
        return rows["ISPARTA", "MERKEZ"], rows["ISPARTA", "SARKIKARAAGAC"]

    def assert_one_cent_rejected(self, source, message, now):
        """Sınırdaki ilçelerin tüm karma ve branş tutarlarını tek tek bir kuruş oynat."""
        from src.ajan3_denetim import denetle

        for row in self.boundary_rows(message):
            for name, target in (("karma", row), *row["branslar"].items()):
                for field in ("ortalama_mevcut_prim_tl", "ortalama_onerilen_prim_tl"):
                    original = target[field]
                    if original is None:
                        continue
                    for delta in (-.01, .01):
                        with self.subTest(ilce=row["ilce"], grup=name, alan=field, fark=delta):
                            target[field] = round(original + delta, 2)
                            self.assertEqual(denetle(message, now, source, self.policies)["durum"], "red")
                    target[field] = original
        self.assertEqual(denetle(message, now, source, self.policies)["durum"], "onay")

    def test_legacy_v2_replays_and_cent_precision(self):
        from src.ajan3_denetim import denetle

        # Beklenen: Merkez önerilen, Şarkikaraağaç mevcut ve önerilen.
        for name, cents in (("oturum_codex_20261223T190535Z_f0d6485c", (29750.78, 16194.23, 22671.92)),
                            ("oturum_codex_20261223T202032Z_696738ff", (29750.77, 16194.22, 22671.91))):
            with self.subTest(oturum=name):
                source, message, now = self.load_run(name)
                self.assertNotIn("prim_toplama_kurali", message["payload"]["output"])
                decision = denetle(message, now, source, self.policies)
                self.assertEqual(decision["durum"], "onay", decision["gerekce"])
                merkez, sarki = self.boundary_rows(message)
                self.assertEqual((merkez["ortalama_onerilen_prim_tl"], sarki["ortalama_mevcut_prim_tl"],
                                  sarki["ortalama_onerilen_prim_tl"]), cents)
                self.assert_one_cent_rejected(source, message, now)

    def test_declared_rule_is_strict(self):
        from src.ajan3_denetim import denetle

        source, message, now = self.load_run("oturum_codex_20261223T190535Z_f0d6485c")
        output = message["payload"]["output"]
        computed = district_scores_v2(source["payload"]["output"]["ilce_tehlike_ozeti"], self.policies)
        for recorded, actual in zip(output["bolge_riskleri"], computed, strict=True):
            for field in ("il_anahtari", "ilce_anahtari", "ortalama_mevcut_prim_tl",
                          "ortalama_onerilen_prim_tl", "branslar"):
                self.assertEqual(recorded[field], actual[field], (recorded["ilce"], field))
        output["prim_toplama_kurali"] = PREMIUM_RULE
        self.assertEqual(denetle(message, now, source, self.policies)["durum"], "onay")
        self.assert_one_cent_rejected(source, message, now)
        for invalid in ("telafili", "", None, []):
            output["prim_toplama_kurali"] = invalid
            self.assertEqual(denetle(message, now, source, self.policies)["durum"], "red", invalid)

        # Eski kaydın telafili sonucu, yeni kuralı beyan ederse kabul edilmez.
        source, message, now = self.load_run("oturum_codex_20261223T202032Z_696738ff")
        message["payload"]["output"]["prim_toplama_kurali"] = PREMIUM_RULE
        decision = denetle(message, now, source, self.policies)
        self.assertEqual(decision["durum"], "red")
        self.assertEqual(len(decision["sorunlu_alanlar"]), 3)
