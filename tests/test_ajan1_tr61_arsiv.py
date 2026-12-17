"""Ajan 1 — TR61 (Antalya, Isparta, Burdur) tarihsel deprem arşivi ve bölge filtresi testleri."""

from __future__ import annotations

import csv
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import acp_cekirdek  # noqa: E402
import ajan1_arsiv  # noqa: E402
import ajan1_toplayici  # noqa: E402
from ajan1_sources.base import AccessDecision, AccessStatus  # noqa: E402


TR61 = ajan1_arsiv.REGION_DEFINITIONS["TR61"]["iller"]


class Ajan1Tr61ArchiveTests(unittest.TestCase):
    def test_parse_archive_location_tr61_and_exclusions(self):
        self.assertEqual(
            ajan1_arsiv.parse_archive_location("GUNEY-YESILOVA (BURDUR) [North East  2.7 km]", TR61),
            ("BURDUR", "YESILOVA", "BURDUR"),
        )
        self.assertEqual(
            ajan1_arsiv.parse_archive_location("YAYLABELI-(BURDUR) [South 1.1 km]", TR61),
            ("BURDUR", "YAYLABELI", "BURDUR"),
        )
        self.assertEqual(
            ajan1_arsiv.parse_archive_location("SUSUZSAHAP-AKSEKI (ANTALYA)", TR61),
            ("ANTALYA", "AKSEKI", "ANTALYA"),
        )
        self.assertEqual(
            ajan1_arsiv.parse_archive_location("KIRKBAS-YALVAC (ISPARTA) [West 3.2 km]", TR61),
            ("ISPARTA", "YALVAC", "ISPARTA"),
        )
        self.assertEqual(
            ajan1_arsiv.parse_archive_location("BURDUR [South 4.0 km]", TR61),
            ("BURDUR", "Merkez", "BURDUR"),
        )
        # Komşu iller ve deniz kayıtları TR61'e dahil edilmez
        self.assertIsNone(ajan1_arsiv.parse_archive_location("DENIZLER-CAL (DENIZLI) [North East 5.0 km]", TR61))
        self.assertIsNone(ajan1_arsiv.parse_archive_location("OREN-FETHIYE (MUGLA) [South West 0.7 km]", TR61))
        self.assertIsNone(ajan1_arsiv.parse_archive_location("CANDIR-SELCUKLU (KONYA) [East 3.7 km]", TR61))
        self.assertIsNone(ajan1_arsiv.parse_archive_location("AKDENIZ", TR61))
        self.assertIsNone(ajan1_arsiv.parse_archive_location("ANTALYA KORFEZI (AKDENIZ)", TR61))

    def test_parse_zeqdb_html_filters_tr61_and_blasts(self):
        now = ajan1_toplayici.utc_now_iso()
        sample_html = (
            "000001\t20240510123456\t2024.05.10\t12:34:56.78\t37.5200\t29.5600\t007.4\t3.5\t0.0\t3.5\t3.4\t0.0\t0.0\tKe\tGUNEY-YESILOVA (BURDUR) [North East  2.7 km]<br>"
            "000002\t20240509100000\t2024.05.09\t10:00:00.00\t37.8000\t30.5500\t005.0\t1.9\t0.0\t1.9\t0.0\t0.0\t0.0\tSm\tMERKEZ (ISPARTA)<br>"
            "000003\t20240508090000\t2024.05.08\t09:00:00.00\t37.7592\t32.2003\t012.1\t2.4\t0.0\t2.4\t0.0\t0.0\t0.0\tKe\tERENKAYA-MERAM (KONYA) [East 2.0 km]<br>"
            "000004\t19710512062515\t1971.05.12\t06:25:15.00\t37.6400\t29.7200\t030.0\t6.2\t0.0\t0.0\t0.0\t6.2\t5.9\tKe\tBURDUR<br>"
        )
        recs, raw_count = ajan1_arsiv.parse_zeqdb_html(sample_html, now, allowed_provinces=TR61)
        self.assertEqual(raw_count, 4)
        self.assertEqual(len(recs), 2)
        self.assertEqual(recs[0]["kayit_id"], "KOERI-ZEQDB-20240510123456")
        self.assertEqual(recs[0]["olay_zamani"], "2024-05-10T12:34:56Z")
        self.assertEqual(recs[0]["buyukluk_turu"], "ML")
        self.assertEqual(recs[0]["il_anahtari"], "BURDUR")
        self.assertEqual(recs[1]["kayit_id"], "KOERI-ZEQDB-19710512062515")
        self.assertEqual(recs[1]["buyukluk"], 6.2)
        self.assertEqual(recs[1]["buyukluk_turu"], "Ms")
        self.assertEqual(recs[1]["ilce"], "Merkez")

    def test_parse_afad_apiv2_items_tr61_only(self):
        now = ajan1_toplayici.utc_now_iso()
        items = [
            {
                "eventID": "737501",
                "location": "Kaş (Antalya)",
                "latitude": "36.201",
                "longitude": "29.635",
                "depth": "11.2",
                "type": "ML",
                "magnitude": "2.6",
                "province": "Antalya",
                "district": "Kaş",
                "date": "2026-12-15T10:20:30",
            },
            {
                "eventID": "737502",
                "location": "Hamur (Ağrı)",
                "latitude": "39.47",
                "longitude": "43.02",
                "depth": "7",
                "type": "ML",
                "magnitude": "1.3",
                "province": "Ağrı",
                "district": "Hamur",
                "date": "2026-12-15T11:00:00",
            },
        ]
        recs = ajan1_arsiv.parse_afad_apiv2_items(items, now, allowed_provinces=TR61)
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0]["kayit_id"], "AFAD-737501")
        self.assertEqual(recs[0]["il_anahtari"], "ANTALYA")
        self.assertEqual(recs[0]["olay_zamani"], "2026-12-15T10:20:30Z")

    def test_deduplicate_records_merges_cross_source_duplicate(self):
        now = ajan1_toplayici.utc_now_iso()
        recs = [
            {
                "kayit_id": "KOERI-20261215132031-001",
                "olay_zamani": "2026-12-15T10:20:31Z",
                "enlem": 36.21,
                "boylam": 29.64,
                "derinlik_km": 10.5,
                "buyukluk": 2.6,
                "buyukluk_turu": "ML",
                "il": "ANTALYA",
                "ilce": "KAS",
                "il_anahtari": "ANTALYA",
                "konum": "KAS (ANTALYA)",
                "kaynak": "kandilli",
                "uretim_zamani": now,
            },
            {
                "kayit_id": "AFAD-737501",
                "olay_zamani": "2026-12-15T10:20:30Z",
                "enlem": 36.20,
                "boylam": 29.63,
                "derinlik_km": 11.2,
                "buyukluk": 2.6,
                "buyukluk_turu": "ML",
                "il": "Antalya",
                "ilce": "Kaş",
                "il_anahtari": "ANTALYA",
                "konum": "Kaş (Antalya)",
                "kaynak": "afad",
                "uretim_zamani": now,
            },
            {
                "kayit_id": "AFAD-737599",
                "olay_zamani": "2026-12-15T12:00:00Z",
                "enlem": 37.76,
                "boylam": 30.55,
                "derinlik_km": 7.0,
                "buyukluk": 2.1,
                "buyukluk_turu": "ML",
                "il": "Isparta",
                "ilce": "Merkez",
                "il_anahtari": "ISPARTA",
                "konum": "Merkez (Isparta)",
                "kaynak": "afad",
                "uretim_zamani": now,
            },
        ]
        deduped = ajan1_arsiv.deduplicate_records(recs)
        self.assertEqual(len(deduped), 2)
        self.assertEqual({r["il_anahtari"] for r in deduped}, {"ANTALYA", "ISPARTA"})

    def test_collect_region_archive_respects_robots_denied(self):
        now = ajan1_toplayici.utc_now_iso()
        checker = mock.Mock(return_value=AccessDecision(AccessStatus.DENIED, "Disallow: /", now))
        fetcher = mock.Mock(side_effect=AssertionError("robots.txt reddettiğinde sorgu atılmamalı"))
        res, summary = ajan1_arsiv.collect_region_archive(
            region_code="TR61",
            start_date=date(2024, 1, 1),
            end_date=date(2024, 12, 31),
            include_live=False,
            robots_checker=checker,
            zeqdb_fetcher=fetcher,
        )
        fetcher.assert_not_called()
        self.assertEqual(res["payload"]["status"], "failed")
        self.assertEqual(summary["toplam_kayit"], 0)
        self.assertEqual(acp_cekirdek.validate_agent_message(res, expected_seq=1), [])

    def test_collect_region_archive_splits_large_window_and_writes_csv(self):
        now = ajan1_toplayici.utc_now_iso()
        checker = mock.Mock(return_value=AccessDecision(AccessStatus.UNKNOWN, "HTTP 404", now))
        calls: list[tuple[date, date]] = []

        def fake_fetch(s: date, e: date, bbox: tuple[float, float, float, float], tip: str) -> tuple[int, str, str]:
            calls.append((s, e))
            if (e - s).days > 200:
                # 50.000 eşiği tetikleyecek sahte yoğun yanıt
                row = "000001\t20240101000000\t2024.01.01\t00:00:00.00\t37.5\t30.0\t5.0\t1.5\t0\t1.5\t0\t0\t0\tKe\tAKDENIZ"
                return 0, "<br>".join([row] * 5), ""
            if s.month == 1:
                return (
                    0,
                    "000001\t20240201100000\t2024.02.01\t10:00:00.00\t37.5\t30.0\t5.0\t2.5\t0\t2.5\t0\t0\t0\tKe\tTEFENNI (BURDUR)<br>",
                    "",
                )
            return (
                0,
                "000001\t20240901100000\t2024.09.01\t10:00:00.00\t36.9\t30.7\t8.0\t3.1\t0\t3.1\t0\t0\t0\tKe\tKEMER (ANTALYA)<br>",
                "",
            )

        with mock.patch.object(ajan1_arsiv, "ZEQDB_SPLIT_THRESHOLD", 4):
            res, summary = ajan1_arsiv.collect_region_archive(
                region_code="TR61",
                start_date=date(2024, 1, 1),
                end_date=date(2024, 12, 31),
                include_live=False,
                wait_sec=0,
                robots_checker=checker,
                zeqdb_fetcher=fake_fetch,
                sleep_fn=lambda _: None,
            )

        self.assertEqual(len(calls), 3)  # 1 tam yıl (bölündü) + 2 yarı yıl
        self.assertEqual(res["payload"]["status"], "success")
        self.assertEqual(res["payload"]["output"]["kayit_sayisi"], 2)
        self.assertEqual(summary["il_dagilimi"], {"ANTALYA": 1, "BURDUR": 1, "ISPARTA": 0})
        self.assertEqual(acp_cekirdek.validate_agent_message(res, expected_seq=1), [])

        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "tr61.csv"
            ajan1_arsiv.write_records_csv(res["payload"]["output"]["kayitlar"], csv_path)
            with csv_path.open("r", encoding="utf-8", newline="") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[0]["il_anahtari"], "ANTALYA")
            self.assertEqual(rows[1]["il_anahtari"], "BURDUR")

    def test_live_parsers_support_tr61_province_filter_and_trailing_dash(self):
        now = ajan1_toplayici.utc_now_iso()
        recent_trt = (datetime.now(timezone.utc) - timedelta(hours=1)).astimezone(ajan1_toplayici.TRT_OFFSET)
        bulletin = (
            f"{recent_trt.strftime('%Y.%m.%d %H:%M:%S')}  37.6623   29.9820        5.7      -.-  1.7  -.-   "
            "YAYLABELI-(BURDUR)                                İlksel\n"
            f"{recent_trt.strftime('%Y.%m.%d %H:%M:%S')}  37.9855   36.1412        5.2      -.-  2.8  -.-   "
            "SAIMBEYLI (ADANA)                                 İlksel\n"
        )
        recs = ajan1_toplayici.parse_kandilli_text(
            bulletin,
            now,
            max_records=0,
            allowed_provinces=ajan1_toplayici.REGION_PROVINCES["TR61"],
        )
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0]["il_anahtari"], "BURDUR")
        self.assertEqual(recs[0]["ilce"], "YAYLABELI")


if __name__ == "__main__":
    unittest.main()
