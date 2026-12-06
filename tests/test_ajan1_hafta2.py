"""Duyuru 12 (İnşa Haftası 2) — Ajan 1 dayanıklılık, güncellik ve geri gönderme (red) döngüsü testleri."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import acp_cekirdek  # noqa: E402
import ajan1_toplayici  # noqa: E402
import ajan2_analiz  # noqa: E402
import ajan3_denetim  # noqa: E402
from ajan1_sources.base import AccessDecision, AccessStatus  # noqa: E402


def _recent_trt_str(hours_ago: int = 1) -> str:
    dt = (datetime.now(timezone.utc) - timedelta(hours=hours_ago)).astimezone(ajan1_toplayici.TRT_OFFSET)
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def _recent_kandilli_line(hours_ago: int = 1, loc: str = "SAIMBEYLI (ADANA)") -> str:
    dt = (datetime.now(timezone.utc) - timedelta(hours=hours_ago)).astimezone(ajan1_toplayici.TRT_OFFSET)
    return (
        f"{dt.strftime('%Y.%m.%d %H:%M:%S')}  37.9855   36.1412        5.2      -.-  3.2  -.-   "
        f"{loc:<50}İlksel\n"
    )


class Ajan1Hafta2ResilienceAndRedLoopTests(unittest.TestCase):
    def test_afad_timeout_then_recovery_with_backoff_and_traces(self):
        now = ajan1_toplayici.utc_now_iso()
        checker = mock.Mock(return_value=AccessDecision(AccessStatus.ALLOWED, "robots.txt izinli", now))
        sleep_fn = mock.Mock()
        valid_row = [{
            "cells": [_recent_trt_str(1), "37.9855", "36.1412", "7.0", "ML", "3.1", "Kozan (Adana)", "Detay"],
            "href": "/event-detail/700001",
        }]
        fetcher = mock.Mock(side_effect=[TimeoutError("sayfa gecikmesi"), (0, valid_row, "")])

        res = ajan1_toplayici.collect_afad_live(
            data_ref="data/ajan1/afad/retry-test.json",
            wait_sec=0,
            max_attempts=2,
            backoff_sec=1.5,
            robots_checker=checker,
            browser_fetcher=fetcher,
            sleep_fn=sleep_fn,
        )
        self.assertEqual(res["payload"]["status"], "success")
        self.assertEqual(res["payload"]["output"]["kayit_sayisi"], 1)
        self.assertEqual(fetcher.call_count, 2)
        sleep_fn.assert_called_once_with(1.5)
        traces = res["payload"]["tool_trace"]
        self.assertEqual([t["tool"] for t in traces], ["robots-check", "playwright", "playwright"])
        self.assertEqual([t["exit_code"] for t in traces], [0, 1, 0])
        self.assertEqual(acp_cekirdek.validate_agent_message(res, expected_seq=1), [])

    def test_afad_empty_dom_retries_and_fails_cleanly_without_crashing(self):
        now = ajan1_toplayici.utc_now_iso()
        checker = mock.Mock(return_value=AccessDecision(AccessStatus.ALLOWED, "robots.txt izinli", now))
        sleep_fn = mock.Mock()
        fetcher = mock.Mock(side_effect=[(0, [], ""), (0, [], "")])

        res = ajan1_toplayici.collect_afad_live(
            data_ref="data/ajan1/afad/empty-test.json",
            wait_sec=0,
            max_attempts=2,
            backoff_sec=1.0,
            robots_checker=checker,
            browser_fetcher=fetcher,
            sleep_fn=sleep_fn,
        )
        self.assertEqual(res["payload"]["status"], "failed")
        self.assertEqual(res["payload"]["output"]["kayit_sayisi"], 0)
        self.assertEqual(fetcher.call_count, 2)
        sleep_fn.assert_called_once_with(1.0)
        self.assertEqual(acp_cekirdek.validate_agent_message(res, expected_seq=1), [])

    def test_robots_blocked_never_retries_and_never_opens_page(self):
        now = ajan1_toplayici.utc_now_iso()
        checker = mock.Mock(return_value=AccessDecision(AccessStatus.DENIED, "Disallow: /", now))
        fetcher = mock.Mock(side_effect=AssertionError("Sayfa hiç açılmamalı"))
        sleep_fn = mock.Mock()

        res = ajan1_toplayici.collect_afad_live(
            data_ref="data/ajan1/afad/blocked-no-retry.json",
            wait_sec=0,
            max_attempts=3,
            backoff_sec=2.0,
            robots_checker=checker,
            browser_fetcher=fetcher,
            sleep_fn=sleep_fn,
        )
        self.assertEqual(res["payload"]["status"], "failed")
        checker.assert_called_once()
        fetcher.assert_not_called()
        sleep_fn.assert_not_called()

    def test_stale_and_future_records_are_filtered_in_ajan1(self):
        now = ajan1_toplayici.utc_now_iso()
        old_trt = (datetime.now(timezone.utc) - timedelta(days=20)).astimezone(ajan1_toplayici.TRT_OFFSET).strftime("%Y-%m-%d %H:%M:%S")
        future_trt = (datetime.now(timezone.utc) + timedelta(days=1)).astimezone(ajan1_toplayici.TRT_OFFSET).strftime("%Y-%m-%d %H:%M:%S")
        fresh_trt = _recent_trt_str(2)
        rows = [
            {"cells": [old_trt, "38.1", "38.1", "7.0", "ML", "2.5", "Yeşilyurt (Malatya)", "Detay"], "href": "/event/10001"},
            {"cells": [future_trt, "38.1", "38.1", "7.0", "ML", "2.5", "Yeşilyurt (Malatya)", "Detay"], "href": "/event/10002"},
            {"cells": [fresh_trt, "38.1", "38.1", "7.0", "ML", "2.5", "Yeşilyurt (Malatya)", "Detay"], "href": "/event/10003"},
        ]
        recs = ajan1_toplayici.parse_afad_rows(rows, now)
        self.assertEqual([r["kayit_id"] for r in recs], ["AFAD-10003"])

    def test_kandilli_transient_error_recovers_on_second_attempt(self):
        now = ajan1_toplayici.utc_now_iso()
        checker = mock.Mock(return_value=AccessDecision(AccessStatus.UNKNOWN, "robots.txt HTTP 404: koeri", now))
        sleep_fn = mock.Mock()
        http_fetcher = mock.Mock(side_effect=[(1, "", "HTTP 503"), (0, _recent_kandilli_line(1), "")])

        res = ajan1_toplayici.collect_kandilli_live(
            data_ref="data/ajan1/kandilli/retry-test.json",
            wait_sec=0,
            allow_academic_404=True,
            max_attempts=2,
            backoff_sec=1.0,
            robots_checker=checker,
            http_fetcher=http_fetcher,
            sleep_fn=sleep_fn,
        )
        self.assertEqual(res["payload"]["status"], "success")
        self.assertEqual(res["payload"]["output"]["kayit_sayisi"], 1)
        self.assertEqual(http_fetcher.call_count, 2)
        sleep_fn.assert_called_once_with(1.0)
        self.assertEqual(acp_cekirdek.validate_agent_message(res, expected_seq=1), [])

    def test_end_to_end_red_loop_ajan2_rejects_ajan1_recovers_ajan3_approves(self):
        """
        Tam geri gönderme döngüsü kanıtı:
        1) Bozuk/bayat Ajan 1 girdisi -> Ajan 2 gerçek red zarfı üretir.
        2) Ajan 1 red zarfını okuyup 1. red turunda taze veri toplar.
        3) Çekirdek (validate_agent_message) + Ajan 2 (policeler.csv eşleme) + Ajan 3 (denetle) ONAY verir.
        """
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            a2_out_bad = tmp_dir / "a2_bad.json"
            red_path = tmp_dir / "ajan2_red.json"

            # 1. Ajan 2 hatalı girdiyi reddeder ve red zarfını yazar
            ok_bad = ajan2_analiz.run_analysis(
                str(ROOT / "tests" / "fixtures" / "ajan1_hatali_girdi.json"),
                str(ROOT / "data" / "policeler.csv"),
                str(a2_out_bad),
                str(red_path),
            )
            self.assertFalse(ok_bad)
            self.assertTrue(red_path.exists())
            red_env = ajan1_toplayici.load_rejection_envelope(red_path)
            self.assertEqual(red_env["durum"], "red")
            self.assertEqual(red_env["hedef_ajan"], "ajan1")
            self.assertEqual(acp_cekirdek.validate_rejection_envelope(red_env), [])

            # 2. Ajan 1 red zarfıyla 1. tur yeniden toplama yapar (run_id ve seq korunur)
            shared_run_id = str(uuid.uuid4())
            now = ajan1_toplayici.utc_now_iso()
            checker = mock.Mock(return_value=AccessDecision(AccessStatus.ALLOWED, "robots.txt izinli", now))
            fresh_rows = [
                {
                    "cells": [_recent_trt_str(1), "37.4500", "35.8100", "7.4", "ML", "3.4", "Kozan (Adana)", "Detay"],
                    "href": "/event-detail/800001",
                },
                {
                    "cells": [_recent_trt_str(2), "38.3500", "38.3000", "6.8", "ML", "3.1", "Yeşilyurt (Malatya)", "Detay"],
                    "href": "/event-detail/800002",
                },
            ]
            fetcher = mock.Mock(return_value=(0, fresh_rows, ""))
            a1_recovered = ajan1_toplayici.collect_afad_live(
                data_ref="data/ajan1/afad/red-sonrasi.json",
                wait_sec=0,
                robots_checker=checker,
                browser_fetcher=fetcher,
                red_zarfi=red_env,
                red_turu=1,
                max_red_tur=2,
                run_id=shared_run_id,
                seq=3,
            )
            self.assertEqual(a1_recovered["envelope"]["run_id"], shared_run_id)
            self.assertEqual(a1_recovered["envelope"]["seq"], 3)
            self.assertEqual(a1_recovered["payload"]["status"], "success")
            self.assertEqual(a1_recovered["payload"]["retry_metadata"]["red_turu"], 1)
            self.assertFalse(a1_recovered["payload"]["retry_metadata"]["limit_asildi"])
            self.assertEqual(a1_recovered["payload"]["tool_trace"][0]["tool"], "red-zarfi-okuma")
            self.assertEqual(acp_cekirdek.validate_agent_message(a1_recovered, expected_seq=3), [])

            # 3. Ajan 2 taze çıktıyı policeler.csv ile eşler ve Ajan 3 onaylar
            a1_path = tmp_dir / "a1_recovered.json"
            a2_out_ok = tmp_dir / "a2_ok.json"
            a1_path.write_text(json.dumps(a1_recovered, ensure_ascii=False), encoding="utf-8")
            ok_good = ajan2_analiz.run_analysis(
                str(a1_path),
                str(ROOT / "data" / "policeler.csv"),
                str(a2_out_ok),
            )
            self.assertTrue(ok_good)
            a2_data = json.loads(a2_out_ok.read_text(encoding="utf-8"))
            self.assertEqual(a2_data["payload"]["status"], "success")
            self.assertGreater(len(a2_data["payload"]["output"]["bolge_riskleri"]), 0)

            decision = ajan3_denetim.denetle(a2_data, datetime.now(timezone.utc))
            self.assertEqual(decision["durum"], "onay")
            self.assertEqual(decision["sorunlu_alanlar"], [])

    def test_red_loop_exceeding_max_tur_stops_cleanly_without_network(self):
        checker = mock.Mock(side_effect=AssertionError("Üst sınır aşıldığında robots/ağ çağrısı yapılmamalı"))
        fetcher = mock.Mock(side_effect=AssertionError("Üst sınır aşıldığında tarayıcı açılmamalı"))
        red_env = {
            "durum": "red",
            "hedef_ajan": "ajan1",
            "gerekce": "kayitlar[0].uretim_zamani 14 günden eski",
            "sorunlu_alanlar": ["kayitlar[0].uretim_zamani"],
        }
        res = ajan1_toplayici.collect_afad_live(
            data_ref="data/ajan1/afad/limit-asildi.json",
            robots_checker=checker,
            browser_fetcher=fetcher,
            red_zarfi=red_env,
            red_turu=3,
            max_red_tur=2,
            seq=5,
        )
        checker.assert_not_called()
        fetcher.assert_not_called()
        self.assertEqual(res["payload"]["status"], "failed")
        self.assertTrue(res["payload"]["retry_metadata"]["limit_asildi"])
        self.assertEqual(res["payload"]["tool_trace"][0]["tool"], "red-zarfi-kontrol")
        self.assertEqual(res["payload"]["tool_trace"][0]["exit_code"], 1)
        self.assertEqual(acp_cekirdek.validate_agent_message(res, expected_seq=5), [])

    def test_red_envelope_for_other_agent_is_not_retried_by_ajan1(self):
        checker = mock.Mock(side_effect=AssertionError("Başka ajanın red zarfında ağa çıkılmamalı"))
        fetcher = mock.Mock(side_effect=AssertionError("Başka ajanın red zarfında tarayıcı açılmamalı"))
        red_env = {
            "durum": "red",
            "hedef_ajan": "ajan2",
            "gerekce": "prim_katsayisi sınır dışı",
            "sorunlu_alanlar": ["payload.output.bolge_riskleri[0].prim_katsayisi"],
        }
        res = ajan1_toplayici.collect_afad_live(
            data_ref="data/ajan1/afad/wrong-target.json",
            robots_checker=checker,
            browser_fetcher=fetcher,
            red_zarfi=red_env,
            red_turu=1,
            max_red_tur=2,
        )
        checker.assert_not_called()
        fetcher.assert_not_called()
        self.assertEqual(res["payload"]["status"], "failed")
        self.assertEqual(acp_cekirdek.validate_agent_message(res, expected_seq=1), [])

    def test_invalid_red_envelope_non_string_fields_fails_cleanly_without_network(self):
        invalid_envelopes = [
            {
                "durum": "red",
                "hedef_ajan": "ajan1",
                "gerekce": "test",
                "sorunlu_alanlar": [123],
            },
            {
                "durum": "red",
                "hedef_ajan": "ajan1",
                "gerekce": "test",
                "sorunlu_alanlar": ["kayitlar[0].kaynak", 123],
            },
            {
                "durum": "red",
                "hedef_ajan": "ajan1",
                "gerekce": "test",
                "sorunlu_alanlar": ["   "],
            },
            {
                "durum": "red",
                "hedef_ajan": None,
                "gerekce": "test",
                "sorunlu_alanlar": ["kayitlar[0].kaynak"],
            },
            {
                "durum": "onay",
                "hedef_ajan": "ajan1",
                "gerekce": "test",
                "sorunlu_alanlar": ["kayitlar[0].kaynak"],
            },
            {
                "durum": "red",
                "hedef_ajan": "ajan1",
                "gerekce": "",
                "sorunlu_alanlar": ["kayitlar[0].kaynak"],
            },
        ]
        for bad_env in invalid_envelopes:
            with self.subTest(bad_env=bad_env):
                self.assertTrue(ajan1_toplayici.validate_rejection_envelope_data(bad_env))
                checker = mock.Mock(side_effect=AssertionError("Geçersiz red zarfında robots kontrolüne çıkılmamalı"))
                fetcher = mock.Mock(side_effect=AssertionError("Geçersiz red zarfında tarayıcı açılmamalı"))
                with mock.patch.dict(sys.modules, {"playwright": None, "playwright.sync_api": None}):
                    res = ajan1_toplayici.collect_afad_live(
                        data_ref="data/ajan1/afad/invalid-red.json",
                        robots_checker=checker,
                        browser_fetcher=fetcher,
                        red_zarfi=bad_env,
                        red_turu=1,
                        max_red_tur=2,
                    )
                checker.assert_not_called()
                fetcher.assert_not_called()
                self.assertEqual(res["payload"]["status"], "failed")
                self.assertEqual(res["payload"]["output"]["kayit_sayisi"], 0)
                self.assertTrue(res["payload"]["retry_metadata"]["gecersiz_red_zarfi"])
                self.assertEqual(res["payload"]["tool_trace"][0]["tool"], "red-zarfi-kontrol")
                self.assertEqual(res["payload"]["tool_trace"][0]["exit_code"], 1)
                self.assertEqual(acp_cekirdek.validate_agent_message(res, expected_seq=1), [])

    def test_cli_invalid_red_envelope_writes_failed_output_without_network_or_crash(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            cases = [
                (
                    "non_string_item",
                    json.dumps({
                        "durum": "red",
                        "hedef_ajan": "ajan1",
                        "gerekce": "bozuk liste öğesi",
                        "sorunlu_alanlar": [123],
                    }),
                ),
                ("malformed_json", "{bozuk json"),
            ]
            for name, raw_content in cases:
                with self.subTest(case=name):
                    red_file = tmp_dir / f"red_{name}.json"
                    out_file = tmp_dir / f"out_{name}.json"
                    red_file.write_text(raw_content, encoding="utf-8")

                    with mock.patch.object(
                        ajan1_toplayici,
                        "evaluate_robots",
                        side_effect=AssertionError("CLI geçersiz red zarfında ağa çıkmamalı"),
                    ) as mocked_robots, mock.patch.object(
                        ajan1_toplayici,
                        "collect_afad_live",
                        side_effect=AssertionError("CLI geçersiz red zarfında toplayıcıyı çağırmamalı"),
                    ) as mocked_collect:
                        exit_code = ajan1_toplayici.main([
                            "--source", "afad",
                            "--red-zarfi", str(red_file),
                            "--tur", "1",
                            "--max-tur", "2",
                            "--output", str(out_file),
                        ])

                    self.assertEqual(exit_code, 1)
                    mocked_robots.assert_not_called()
                    mocked_collect.assert_not_called()
                    self.assertTrue(out_file.exists(), "Hata çıktısı dosyası yazılmalıydı")
                    written = json.loads(out_file.read_text(encoding="utf-8"))
                    self.assertEqual(written["payload"]["status"], "failed")
                    self.assertEqual(written["payload"]["output"]["kayit_sayisi"], 0)
                    self.assertTrue(written["payload"]["retry_metadata"]["gecersiz_red_zarfi"])
                    self.assertEqual(written["payload"]["tool_trace"][0]["tool"], "red-zarfi-kontrol")
                    self.assertEqual(written["payload"]["tool_trace"][0]["exit_code"], 1)
                    self.assertEqual(acp_cekirdek.validate_agent_message(written, expected_seq=1), [])


if __name__ == "__main__":
    unittest.main()
