"""Ajan 1 canlı toplayıcı, Core (acp_cekirdek) ve Ajan 2 uyumluluk testleri."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import acp_cekirdek  # noqa: E402
import ajan1_toplayici  # noqa: E402
import ajan2_analiz  # noqa: E402


class Ajan1ToplayiciTests(unittest.TestCase):
    def test_turkey_location_parsing_and_no_fabrication(self):
        self.assertEqual(
            ajan1_toplayici.parse_turkey_location("Yeşilyurt (Malatya)"),
            ("Malatya", "Yeşilyurt", "MALATYA"),
        )
        self.assertEqual(
            ajan1_toplayici.parse_turkey_location("BOZTAHTA-ALADAG (ADANA)"),
            ("ADANA", "ALADAG", "ADANA"),
        )
        self.assertEqual(
            ajan1_toplayici.parse_turkey_location("Pazarcık (Kahramanmaraş)"),
            ("Kahramanmaraş", "Pazarcık", "KAHRAMANMARAS"),
        )
        # Yurt dışı / deniz kayıtlarında il/ilçe uydurulmaz
        self.assertIsNone(ajan1_toplayici.parse_turkey_location("GIRIT ADASI (AKDENIZ)"))
        self.assertIsNone(ajan1_toplayici.parse_turkey_location("MARMARA DENIZI"))
        self.assertIsNone(ajan1_toplayici.parse_turkey_location("Ege Denizi"))

    def test_afad_parse_and_core_ajan2_compatibility(self):
        now = ajan1_toplayici.utc_now_iso()
        sample = [
            {
                "cells": ["2026-12-05 15:41:48", "38.13683", "38.11867", "7.0", "ML", "2.9", "Yeşilyurt (Malatya)", "Detay"],
                "href": "/event-detail/601233",
            },
            {
                "cells": ["2026-12-05 15:30:00", "35.10", "25.20", "10.0", "ML", "3.1", "Ege Denizi", "Detay"],
                "href": "/event-detail/601230",
            },
        ]
        recs = ajan1_toplayici.parse_afad_rows(sample, now)
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0]["kayit_id"], "AFAD-601233")
        self.assertEqual(recs[0]["olay_zamani"], "2026-12-05T12:41:48Z")
        self.assertEqual(recs[0]["il_anahtari"], "MALATYA")

        msg = ajan1_toplayici.build_task_result(
            records=recs,
            source_url=ajan1_toplayici.AFAD_URL,
            fetched_at=now,
            data_ref="data/ajan1/afad/afad-canli-task-result.json",
            summary="AFAD test sonucu",
            tool_trace=[{
                "tool": "playwright",
                "command": "chromium.goto(AFAD_URL)",
                "started_at": now,
                "finished_at": now,
                "exit_code": 0,
            }],
        )
        self.assertEqual(acp_cekirdek.validate_agent_message(msg, expected_seq=1), [])
        ok, errs = ajan2_analiz.validate_input_data(msg)
        self.assertTrue(ok, errs)
        self.assertTrue(ajan2_analiz.eligible_for_turkey(recs[0]))

    def test_kandilli_parse_and_core_ajan2_compatibility(self):
        now = ajan1_toplayici.utc_now_iso()
        bulletin = (
            "2026.12.05 15:40:51  35.4893   24.8223       11.9      -.-  2.0  -.-   "
            "GIRIT ADASI (AKDENIZ)                             İlksel\n"
            "2026.12.05 15:21:24  37.9855   36.1412        5.2      -.-  2.8  -.-   "
            "SAIMBEYLI (ADANA)                                 İlksel\n"
        )
        recs = ajan1_toplayici.parse_kandilli_text(bulletin, now)
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0]["kaynak"], "kandilli")
        self.assertEqual(recs[0]["il_anahtari"], "ADANA")
        self.assertEqual(recs[0]["olay_zamani"], "2026-12-05T12:21:24Z")

        msg = ajan1_toplayici.build_task_result(
            records=recs,
            source_url=ajan1_toplayici.KANDILLI_URL,
            fetched_at=now,
            data_ref="data/ajan1/kandilli/kandilli-canli-task-result.json",
            summary="Kandilli test sonucu",
            tool_trace=[{
                "tool": "python-requests",
                "command": "requests.get(KANDILLI_URL)",
                "started_at": now,
                "finished_at": now,
                "exit_code": 0,
            }],
        )
        self.assertEqual(acp_cekirdek.validate_agent_message(msg, expected_seq=1), [])
        ok, errs = ajan2_analiz.validate_input_data(msg)
        self.assertTrue(ok, errs)
        self.assertTrue(ajan2_analiz.eligible_for_turkey(recs[0]))

    def test_self_test_returns_valid_contract(self):
        msg = ajan1_toplayici.run_self_test()
        self.assertEqual(msg["payload"]["status"], "success")
        self.assertEqual(acp_cekirdek.validate_agent_message(msg, expected_seq=1), [])
        ok, errs = ajan2_analiz.validate_input_data(msg)
        self.assertTrue(ok, errs)


if __name__ == "__main__":
    unittest.main()
