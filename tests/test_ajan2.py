import unittest
import os
import json
from src.ajan2_analiz import validate_input_data, run_analysis

class TestAjan2(unittest.TestCase):
    def setUp(self):
        self.valid_input = "data/ornek-ajan1.json"
        self.policeler = "data/policeler.csv"
        self.output = "data/ornek-ajan2.json"
        self.corrupt_input = "tests/fixtures/ajan1_hatali_girdi.json"
        self.red_output = "logs/ajan2-red-kaydi.json"

    def test_01_valid_analysis_generates_output(self):
        res = run_analysis(self.valid_input, self.policeler, self.output)
        self.assertTrue(res)
        self.assertTrue(os.path.exists(self.output))
        with open(self.output, "r", encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual(data["envelope"]["source_agent"], "ajan2")
        self.assertEqual(data["envelope"]["target_agent"], "ajan3")
        self.assertIn("bolge_riskleri", data["payload"]["output"])
        self.assertGreater(len(data["payload"]["output"]["bolge_riskleri"]), 0)

    def test_02_corrupt_input_triggers_rejection(self):
        res = run_analysis(self.corrupt_input, self.policeler, self.output, self.red_output)
        self.assertFalse(res)
        self.assertTrue(os.path.exists(self.red_output))
        with open(self.red_output, "r", encoding="utf-8") as f:
            red_data = json.load(f)
        self.assertEqual(red_data["payload"]["durum"], "red")
        self.assertEqual(red_data["payload"]["hedef_ajan"], "ajan1")
        self.assertGreater(len(red_data["payload"]["sorunlu_alanlar"]), 0)

if __name__ == "__main__":
    unittest.main()
