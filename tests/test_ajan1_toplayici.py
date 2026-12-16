"""Ajan 1 canlı toplayıcı, Core (acp_cekirdek) ve Ajan 2 uyumluluk testleri."""

from __future__ import annotations

import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import acp_cekirdek  # noqa: E402
import ajan1_toplayici  # noqa: E402
import ajan2_analiz  # noqa: E402
from ajan1_sources.base import AccessDecision, AccessStatus  # noqa: E402


def _recent_trt_and_utc(hours_ago: int = 1) -> tuple[str, str, str]:
    dt_utc = (datetime.now(timezone.utc) - timedelta(hours=hours_ago)).replace(microsecond=0)
    dt_trt = dt_utc.astimezone(ajan1_toplayici.TRT_OFFSET)
    return (
        dt_trt.strftime("%Y-%m-%d %H:%M:%S"),
        dt_trt.strftime("%Y.%m.%d %H:%M:%S"),
        dt_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
    )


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
        trt_1, _, utc_1 = _recent_trt_and_utc(1)
        trt_2, _, _ = _recent_trt_and_utc(2)
        sample = [
            {
                "cells": [trt_1, "38.13683", "38.11867", "7.0", "ML", "2.9", "Yeşilyurt (Malatya)", "Detay"],
                "href": "/event-detail/601233",
            },
            {
                "cells": [trt_2, "35.10", "25.20", "10.0", "ML", "3.1", "Ege Denizi", "Detay"],
                "href": "/event-detail/601230",
            },
        ]
        recs = ajan1_toplayici.parse_afad_rows(sample, now)
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0]["kayit_id"], "AFAD-601233")
        self.assertEqual(recs[0]["olay_zamani"], utc_1)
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
        _, kandilli_1, _ = _recent_trt_and_utc(1)
        _, kandilli_2, utc_2 = _recent_trt_and_utc(2)
        bulletin = (
            f"{kandilli_1}  35.4893   24.8223       11.9      -.-  2.0  -.-   "
            "GIRIT ADASI (AKDENIZ)                             İlksel\n"
            f"{kandilli_2}  37.9855   36.1412        5.2      -.-  2.8  -.-   "
            "SAIMBEYLI (ADANA)                                 İlksel\n"
        )
        recs = ajan1_toplayici.parse_kandilli_text(bulletin, now)
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0]["kaynak"], "kandilli")
        self.assertEqual(recs[0]["il_anahtari"], "ADANA")
        self.assertEqual(recs[0]["olay_zamani"], utc_2)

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

    def test_afad_blocked_or_unknown_robots_never_opens_target_page(self):
        now = ajan1_toplayici.utc_now_iso()
        cases = (
            (AccessStatus.DENIED, "robots.txt Disallow: /last-earthquakes.html", True),
            (AccessStatus.UNKNOWN, "robots.txt okunamadı (timeout)", True),
            (AccessStatus.UNKNOWN, "robots.txt Content-Type text/plain değil (HTML fallback)", False),
        )
        for status, reason, allow_html in cases:
            with self.subTest(status=status, allow_html=allow_html):
                browser_fetcher = mock.Mock(side_effect=AssertionError("Hedef sayfa açılmamalıydı"))
                checker = mock.Mock(return_value=AccessDecision(status, reason, now))
                with mock.patch.dict(sys.modules, {"playwright": None, "playwright.sync_api": None}):
                    res = ajan1_toplayici.collect_afad_live(
                        data_ref="data/ajan1/afad/blocked.json",
                        robots_checker=checker,
                        browser_fetcher=browser_fetcher,
                        allow_approved_html_fallback=allow_html,
                    )
                checker.assert_called_once_with(ajan1_toplayici.AFAD_URL, ajan1_toplayici.USER_AGENT)
                browser_fetcher.assert_not_called()
                self.assertEqual(res["payload"]["status"], "failed")
                self.assertEqual(res["payload"]["output"]["kayit_sayisi"], 0)
                self.assertEqual(res["payload"]["output"]["kayitlar"], [])
                self.assertEqual(res["payload"]["tool_trace"][0]["tool"], "robots-check")
                self.assertEqual(res["payload"]["tool_trace"][0]["exit_code"], 1)
                self.assertEqual(acp_cekirdek.validate_agent_message(res, expected_seq=1), [])

    def test_afad_issue57_html_fallback_proceeds_with_trace(self):
        now = ajan1_toplayici.utc_now_iso()
        trt_1, _, _ = _recent_trt_and_utc(1)
        checker = mock.Mock(return_value=AccessDecision(
            AccessStatus.UNKNOWN,
            "robots.txt Content-Type text/plain değil: https://deprem.afad.gov.tr/robots.txt",
            now,
        ))
        browser_fetcher = mock.Mock(return_value=(
            0,
            [{
                "cells": [trt_1, "38.13683", "38.11867", "7.0", "ML", "2.9", "Yeşilyurt (Malatya)", "Detay"],
                "href": "/event-detail/601233",
            }],
            "",
        ))
        res = ajan1_toplayici.collect_afad_live(
            data_ref="data/ajan1/afad/issue57.json",
            wait_sec=0,
            robots_checker=checker,
            browser_fetcher=browser_fetcher,
        )
        checker.assert_called_once()
        browser_fetcher.assert_called_once_with(ajan1_toplayici.AFAD_URL, 0)
        self.assertEqual(res["payload"]["status"], "success")
        self.assertIn("Issue #57", res["payload"]["tool_trace"][0]["command"])
        self.assertEqual(res["payload"]["tool_trace"][0]["exit_code"], 0)
        self.assertEqual(acp_cekirdek.validate_agent_message(res, expected_seq=1), [])

    def test_afad_allowed_robots_opens_page_and_returns_valid_result(self):
        now = ajan1_toplayici.utc_now_iso()
        trt_1, _, _ = _recent_trt_and_utc(1)
        checker = mock.Mock(return_value=AccessDecision(AccessStatus.ALLOWED, "robots.txt izinli", now))
        browser_fetcher = mock.Mock(return_value=(
            0,
            [{
                "cells": [trt_1, "38.13683", "38.11867", "7.0", "ML", "2.9", "Yeşilyurt (Malatya)", "Detay"],
                "href": "/event-detail/601233",
            }],
            "",
        ))
        res = ajan1_toplayici.collect_afad_live(
            data_ref="data/ajan1/afad/allowed.json",
            wait_sec=0,
            robots_checker=checker,
            browser_fetcher=browser_fetcher,
        )
        checker.assert_called_once()
        browser_fetcher.assert_called_once_with(ajan1_toplayici.AFAD_URL, 0)
        self.assertEqual(res["payload"]["status"], "success")
        self.assertEqual(res["payload"]["output"]["kayit_sayisi"], 1)
        self.assertEqual(acp_cekirdek.validate_agent_message(res, expected_seq=1), [])

    def test_mgm_failed_or_disallowed_robots_never_opens_target_page(self):
        now = ajan1_toplayici.utc_now_iso()
        for status, reason in (
            (AccessStatus.DENIED, "robots.txt Disallow: /Meteouyari/turkiye.aspx"),
            (AccessStatus.UNKNOWN, "robots.txt okunamadı (timeout)"),
        ):
            with self.subTest(status=status):
                navigator = mock.Mock(side_effect=AssertionError("MGM hedef sayfası açılmamalıydı"))
                checker = mock.Mock(return_value=AccessDecision(status, reason, now))
                with mock.patch.dict(sys.modules, {"playwright": None, "playwright.sync_api": None}):
                    res = ajan1_toplayici.collect_mgm_status(
                        data_ref="data/ajan1/mgm/blocked.json",
                        robots_checker=checker,
                        browser_navigator=navigator,
                    )
                checker.assert_called_once_with(ajan1_toplayici.MGM_UYARI_URL, ajan1_toplayici.USER_AGENT)
                navigator.assert_not_called()
                self.assertEqual(res["payload"]["status"], "failed")
                self.assertEqual(len(res["payload"]["tool_trace"]), 1)
                self.assertEqual(res["payload"]["tool_trace"][0]["tool"], "robots-check")
                self.assertEqual(res["payload"]["tool_trace"][0]["exit_code"], 1)
                self.assertEqual(acp_cekirdek.validate_agent_message(res, expected_seq=1), [])

    def test_kandilli_denied_or_unknown_robots_never_fetches_when_not_approved_404(self):
        now = ajan1_toplayici.utc_now_iso()
        cases = (
            (AccessStatus.DENIED, "robots.txt Disallow: /scripts/lst0.asp", True),
            (AccessStatus.UNKNOWN, "robots.txt okunamadı (timeout)", True),
            (AccessStatus.UNKNOWN, "robots.txt HTTP 404: http://www.koeri.boun.edu.tr/robots.txt", False),
        )
        for status, reason, allow_404 in cases:
            with self.subTest(status=status, allow_404=allow_404):
                http_fetcher = mock.Mock(side_effect=AssertionError("Kandilli hedef sayfası açılmamalıydı"))
                checker = mock.Mock(return_value=AccessDecision(status, reason, now))
                res = ajan1_toplayici.collect_kandilli_live(
                    data_ref="data/ajan1/kandilli/blocked.json",
                    wait_sec=0,
                    robots_checker=checker,
                    http_fetcher=http_fetcher,
                    allow_academic_404=allow_404,
                )
                checker.assert_called_once_with(ajan1_toplayici.KANDILLI_URL, ajan1_toplayici.USER_AGENT)
                http_fetcher.assert_not_called()
                self.assertEqual(res["payload"]["status"], "failed")
                self.assertEqual(acp_cekirdek.validate_agent_message(res, expected_seq=1), [])

    def test_kandilli_issue57_404_proceeds_with_trace(self):
        now = ajan1_toplayici.utc_now_iso()
        _, kandilli_1, _ = _recent_trt_and_utc(1)
        checker = mock.Mock(return_value=AccessDecision(
            AccessStatus.UNKNOWN,
            "robots.txt okunamadı (http://www.koeri.boun.edu.tr/robots.txt): HTTP Error 404: Not Found",
            now,
        ))
        bulletin = (
            f"{kandilli_1}  37.9855   36.1412        5.2      -.-  2.8  -.-   "
            "SAIMBEYLI (ADANA)                                 İlksel\n"
        )
        http_fetcher = mock.Mock(return_value=(0, bulletin, ""))
        res = ajan1_toplayici.collect_kandilli_live(
            data_ref="data/ajan1/kandilli/issue57.json",
            wait_sec=0,
            robots_checker=checker,
            http_fetcher=http_fetcher,
        )
        checker.assert_called_once()
        http_fetcher.assert_called_once_with(ajan1_toplayici.KANDILLI_URL)
        self.assertEqual(res["payload"]["status"], "success")
        self.assertIn("Issue #57", res["payload"]["tool_trace"][0]["command"])
        self.assertEqual(res["payload"]["tool_trace"][0]["exit_code"], 0)
        self.assertEqual(acp_cekirdek.validate_agent_message(res, expected_seq=1), [])


if __name__ == "__main__":
    unittest.main()
