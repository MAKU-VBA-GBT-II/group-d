import copy
import json
import tempfile
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path
from src.ajan2_analiz import validate_input_data, run_analysis, normalize_records

class TestAjan2(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(Path("data/ornek-ajan1.json").read_text(encoding="utf-8"))
        self.now = datetime.now(timezone.utc)
        self.data["envelope"]["created_at"] = self.now.strftime("%Y-%m-%dT%H:%M:%SZ")
        p = self.data["payload"]
        stamp = self.now.strftime("%Y-%m-%dT%H:%M:%SZ")
        p["source_ref"]["fetched_at"] = stamp
        rows = normalize_records(p)
        for row in rows:
            row["uretim_zamani"] = stamp
        p["output"]["kayitlar"] = rows
        p["output"]["kayit_sayisi"] = len(rows)
        p.pop("data", None)

    def test_valid(self):
        self.assertEqual(validate_input_data(self.data, self.now), (True, []))

    def test_all_required_fields(self):
        for field in ("kayit_id", "olay_zamani", "enlem", "boylam", "derinlik_km", "buyukluk", "il", "ilce", "il_anahtari", "kaynak", "uretim_zamani"):
            with self.subTest(field=field):
                data = copy.deepcopy(self.data)
                row = data["payload"]["output"]["kayitlar"][0]
                del row[field]
                if field == "olay_zamani":
                    row.pop("tarih_saat", None)
                self.assertFalse(validate_input_data(data, self.now)[0])

    def test_canonical_timestamp_alias(self):
        row = self.data["payload"]["output"]["kayitlar"][0]
        row["tarih_saat"] = row.pop("olay_zamani")
        self.assertEqual(validate_input_data(self.data, self.now), (True, []))

    def test_geonet_policy(self):
        rows = self.data["payload"]["output"]["kayitlar"]
        foreign = dict(rows[0], kayit_id="NZ-TEST", kaynak="geonet", konum="New Zealand")
        foreign["tarih_saat"] = foreign.pop("olay_zamani")
        foreign["eksik_alanlar"] = ["il", "ilce", "il_anahtari", "enlem", "boylam", "derinlik_km"]
        for field in foreign["eksik_alanlar"]:
            foreign[field] = None
        rows.append(foreign)
        self.data["payload"]["output"]["kayit_sayisi"] = len(rows)
        self.assertEqual(validate_input_data(self.data, self.now), (True, []))
        with tempfile.TemporaryDirectory() as tmp:
            inp, out = (Path(tmp) / x for x in ("in.json", "out.json"))
            inp.write_text(json.dumps(self.data), encoding="utf-8")
            self.assertTrue(run_analysis(str(inp), "data/policeler.csv", str(out)))
            result = json.loads(out.read_text(encoding="utf-8"))
            self.assertTrue(result["payload"]["output"]["bolge_riskleri"])
            for row in result["payload"]["output"]["bolge_riskleri"]:
                self.assertNotIn("NZ-TEST", row["kaynak"])
            self.data["payload"]["output"]["kayitlar"] = [foreign]
            self.data["payload"]["output"]["kayit_sayisi"] = 1
            inp.write_text(json.dumps(self.data), encoding="utf-8")
            self.assertTrue(run_analysis(str(inp), "data/policeler.csv", str(out)))
            result = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(result["payload"]["status"], "partial")
            self.assertEqual(result["payload"]["output"]["bolge_riskleri"], [])
        foreign["eksik_alanlar"].remove("il")
        self.assertFalse(validate_input_data(self.data, self.now)[0])

    def test_real_geonet_pr51(self):
        data = json.loads(Path("tests/fixtures/ajan1_geonet_pr51.json").read_text(encoding="utf-8"))
        now = datetime(2026, 12, 2, 18, 0, tzinfo=timezone.utc)
        self.assertEqual(validate_input_data(data, now), (True, []))
        self.assertEqual(len(data["payload"]["output"]["kayitlar"]), 10)
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out.json"
            with patch("src.ajan2_analiz.validate_input_data", side_effect=lambda d: validate_input_data(d, now)):
                self.assertTrue(run_analysis("tests/fixtures/ajan1_geonet_pr51.json", "data/policeler.csv", str(out)))
            result = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(result["payload"]["status"], "partial")
            self.assertEqual(result["payload"]["output"]["records"], 0)
            self.assertEqual(result["payload"]["output"]["bolge_riskleri"], [])

    def test_stale(self):
        self.data["payload"]["output"]["kayitlar"][0]["uretim_zamani"] = (self.now - timedelta(days=15)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.assertFalse(validate_input_data(self.data, self.now)[0])

    def test_count(self):
        self.data["payload"]["output"]["kayit_sayisi"] += 1
        self.assertFalse(validate_input_data(self.data, self.now)[0])

    def test_after_30(self):
        rows = self.data["payload"]["output"]["kayitlar"]
        row = dict(rows[0], kayit_id="TEST-31")
        del row["kaynak"]
        rows.extend([dict(rows[0], kayit_id=f"TEST-{i}") for i in range(30)])
        rows.append(row)
        self.data["payload"]["output"]["kayit_sayisi"] = len(rows)
        self.assertFalse(validate_input_data(self.data, self.now)[0])

    def test_analysis_and_red(self):
        with tempfile.TemporaryDirectory() as tmp:
            inp, out, red = (Path(tmp) / x for x in ("in.json", "out.json", "red.json"))
            inp.write_text(json.dumps(self.data), encoding="utf-8")
            self.assertTrue(run_analysis(str(inp), "data/policeler.csv", str(out), str(red)))
            result = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(result["envelope"]["seq"], self.data["envelope"]["seq"] + 1)
            self.assertEqual(result["envelope"]["run_id"], self.data["envelope"]["run_id"])
            self.assertTrue(result["payload"]["output"]["bolge_riskleri"])
            ids = {r["kayit_id"] for r in self.data["payload"]["output"]["kayitlar"]}
            for row in result["payload"]["output"]["bolge_riskleri"]:
                self.assertTrue(set(row["kaynak"].split(",")) <= ids)
            del self.data["payload"]["output"]["kayitlar"][0]["kaynak"]
            inp.write_text(json.dumps(self.data), encoding="utf-8")
            self.assertFalse(run_analysis(str(inp), "data/policeler.csv", str(out), str(red)))
            packet = json.loads(red.read_text(encoding="utf-8"))
            self.assertEqual(set(packet), {"durum", "hedef_ajan", "gerekce", "sorunlu_alanlar"})
            self.assertEqual(packet["durum"], "red")

if __name__ == "__main__":
    unittest.main()
