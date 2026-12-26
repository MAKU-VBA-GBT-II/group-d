"""TR61 sentetik portföy regresyon testleri."""
import csv
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from simulasyon import police_uret, csv_yaz, il_anahtari_uret
from ajan1_tehlike import TR61_DISTRICT_CATALOG


class TestTR61Portfolio(unittest.TestCase):
    def test_coverage(self):
        rows = police_uret(tr61=True)
        expected = {(d["il_anahtari"], d["ilce_anahtari"]) for d in TR61_DISTRICT_CATALOG}
        actual = {(r["il_anahtari"], il_anahtari_uret(r["ilce"])) for r in rows}
        self.assertEqual(len(rows), 250)
        self.assertEqual(len(expected), 43)
        self.assertEqual(actual, expected)
        self.assertEqual(len({r["police_id"] for r in rows}), 250)

    def test_reproducible(self):
        self.assertEqual(police_uret(tr61=True), police_uret(tr61=True))

    def test_insufficient_count(self):
        with self.assertRaises(ValueError):
            police_uret(satir_sayisi=42, tr61=True)

    def test_bom_free_and_no_prim_tutari(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "policeler.csv"
            csv_yaz(police_uret(tr61=True), str(path))
            self.assertFalse(path.read_bytes().startswith(b"\xef\xbb\xbf"))
            with path.open(encoding="utf-8", newline="") as f:
                reader = csv.DictReader(f)
                self.assertNotIn("prim_tutari", reader.fieldnames or [])
                self.assertEqual(len(list(reader)), 250)
        committed = Path(__file__).resolve().parents[1] / "data" / "policeler-tr61.csv"
        with committed.open(encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f)
            self.assertNotIn("prim_tutari", reader.fieldnames or [])
            self.assertEqual(len(list(reader)), 250)


if __name__ == "__main__":
    unittest.main()
