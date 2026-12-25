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
            ("Burdur", "Yeşilova", "BURDUR"),
        )
        # Sonda tireli KOERI merkez köy kayıtları (HALICILAR-, YAYLABELI-) Burdur Merkez ilçeye eşlenir
        self.assertEqual(
            ajan1_arsiv.parse_archive_location("YAYLABELI-(BURDUR) [South 1.1 km]", TR61),
            ("Burdur", "Merkez", "BURDUR"),
        )
        self.assertEqual(
            ajan1_arsiv.parse_archive_location("HALICILAR- (BURDUR) [South 0.7 km]", TR61),
            ("Burdur", "Merkez", "BURDUR"),
        )
        self.assertEqual(
            ajan1_arsiv.parse_archive_location("SUSUZSAHAP-AKSEKI (ANTALYA)", TR61),
            ("Antalya", "Akseki", "ANTALYA"),
        )
        self.assertEqual(
            ajan1_arsiv.parse_archive_location("KIRKBAS-YALVAC (ISPARTA) [West 3.2 km]", TR61),
            ("Isparta", "Yalvaç", "ISPARTA"),
        )
        self.assertEqual(
            ajan1_arsiv.parse_archive_location("BURDUR [South 4.0 km]", TR61),
            ("Burdur", "Merkez", "BURDUR"),
        )
        self.assertEqual(
            ajan1_arsiv.parse_archive_location("KALE (ANTALYA)", TR61),
            ("Antalya", "Demre", "ANTALYA"),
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
                include_hazard=False,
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
        self.assertEqual(recs[0]["ilce"], "Merkez")

    def test_collect_region_archive_respects_red_envelope_max_tur(self):
        red = {
            "durum": "red",
            "hedef_ajan": "ajan1",
            "gerekce": "uretim_zamani bayat",
            "sorunlu_alanlar": ["payload.source_ref.fetched_at"],
        }
        fetcher = mock.Mock(side_effect=AssertionError("üst sınır aşıldığında ağa çıkılmamalı"))
        res, summary = ajan1_arsiv.collect_region_archive(
            region_code="TR61",
            include_live=False,
            include_hazard=False,
            red_zarfi=red,
            red_turu=3,
            max_red_tur=2,
            zeqdb_fetcher=fetcher,
        )
        fetcher.assert_not_called()
        self.assertEqual(res["payload"]["status"], "failed")
        self.assertTrue(res["payload"]["retry_metadata"]["limit_asildi"])
        self.assertEqual(summary["toplam_kayit"], 0)
        self.assertEqual(acp_cekirdek.validate_agent_message(res, expected_seq=1), [])

    def test_collect_region_archive_baseline_merge_and_hazard_embed(self):
        import json
        import acp_zincir

        now = ajan1_toplayici.utc_now_iso()
        checker = mock.Mock(return_value=AccessDecision(AccessStatus.UNKNOWN, "HTTP 404", now))
        fake_gem = {
            "type": "FeatureCollection",
            "features": [{
                "type": "Feature",
                "properties": {
                    "catalog_id": "ME_TRCS_TEST",
                    "catalog_name": "EMME",
                    "slip_type": "Normal",
                    "net_slip_rate": "(1.2,0.5,2.0)",
                },
                "geometry": {"type": "LineString", "coordinates": [[30.25, 37.70], [30.35, 37.75]]},
            }],
        }
        fake_curve = [
            {"iml": 0.05, "poe": 0.70},
            {"iml": 0.10, "poe": 0.50},
            {"iml": 0.30, "poe": 0.10},
            {"iml": 0.70, "poe": 0.02},
        ]

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            baseline_path = tmp_dir / "baseline.json"
            baseline_msg = ajan1_toplayici.build_task_result(
                records=[{
                    "kayit_id": "KOERI-ZEQDB-19141003220702",
                    "olay_zamani": "1914-10-03T22:07:02Z",
                    "tarih_saat": "1914-10-03T22:07:02Z",
                    "enlem": 37.70,
                    "boylam": 30.27,
                    "derinlik_km": 14.0,
                    "buyukluk": 6.9,
                    "buyukluk_turu": "Ms",
                    "il": "BURDUR",
                    "ilce": "HALICILAR",
                    "il_anahtari": "BURDUR",
                    "konum": "HALICILAR- (BURDUR) [South 0.7 km]",
                    "kaynak": "kandilli",
                    "uretim_zamani": "2026-12-01T00:00:00Z",
                    "eksik_alanlar": [],
                }],
                source_url=ajan1_arsiv.KOERI_ZEQDB_URL,
                fetched_at="2026-12-01T00:00:00Z",
                data_ref="baseline.json",
                summary="test baseline",
                tool_trace=[{"tool": "test", "command": "test", "started_at": now, "finished_at": now, "exit_code": 0}],
            )
            baseline_path.write_text(json.dumps(baseline_msg), encoding="utf-8")

            res, summary = ajan1_arsiv.collect_region_archive(
                region_code="TR61",
                include_live=False,
                include_hazard=True,
                refresh_hazard=True,
                full_refresh=False,
                baseline_json_path=baseline_path,
                hazard_json_path=tmp_dir / "haz.json",
                hazard_csv_path=tmp_dir / "haz.csv",
                faults_geojson_path=tmp_dir / "faults.geojson",
                wait_sec=0,
                robots_checker=checker,
                gem_fetcher=lambda: (0, fake_gem, ""),
                efehr_fetcher=lambda lat, lon, imt: (0, fake_curve, ""),
                sleep_fn=lambda _: None,
            )
            self.assertEqual(res["payload"]["status"], "success")
            recs = res["payload"]["output"]["kayitlar"]
            self.assertEqual(len(recs), 1)
            self.assertEqual(recs[0]["ilce"], "Merkez")
            self.assertEqual(recs[0]["ilce_anahtari"], "MERKEZ")
            self.assertTrue(recs[0]["resmi_ilce_eslesti"])
            self.assertEqual(len(res["payload"]["output"]["ilce_tehlike_ozeti"]), 43)
            self.assertEqual(summary["resmi_ilce_eslesen_kayit"], 1)
            self.assertEqual(acp_cekirdek.validate_agent_message(res, expected_seq=1), [])

        prompt = acp_zincir._build_ajan1_prompt(
            user_task="TR61 görevi",
            source="tr61-arsiv",
            out_rel="runs/demo/tur_0_ajan1.json",
            run_id="11111111-1111-4111-8111-111111111111",
            seq=1,
            max_records=0,
        )
        self.assertIn("--source tr61-arsiv --region TR61", prompt)

    def _collect_with_hazard_age(self, days, status="success", include_live=True):
        """Yerel tehlike verisi `days` günlükken zincirin yaptığı artımlı toplama."""
        import json
        from datetime import datetime, timedelta, timezone

        def stamp(age):
            return (datetime.now(timezone.utc) - timedelta(days=age)).strftime("%Y-%m-%dT%H:%M:%SZ")

        cached = json.loads((ROOT / "data/ajan1/tr61/tr61-ilce-tehlike.json").read_text(encoding="utf-8"))
        for source in cached["kaynaklar"]:
            source["fetched_at"] = stamp(days)
        fresh = json.loads(json.dumps(cached))
        fresh["status"] = status
        for source in fresh["kaynaklar"]:
            source["fetched_at"] = stamp(0)
        now = ajan1_toplayici.utc_now_iso()
        checker = mock.Mock(return_value=AccessDecision(AccessStatus.UNKNOWN, "HTTP 404", now))
        fresh["tool_trace"] = [{"tool": "test", "command": "test", "started_at": now, "finished_at": now,
                                "exit_code": 0 if status == "success" else 1}]
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
                ajan1_arsiv, "collect_tr61_hazard_and_faults",
                return_value=(fresh, {"type": "FeatureCollection", "features": []})) as collect:
            path = Path(tmp) / "haz.json"
            path.write_text(json.dumps(cached), encoding="utf-8")
            result, _ = ajan1_arsiv.collect_region_archive(
                include_live=include_live, full_refresh=False,
                baseline_json_path=ROOT / "data/ajan1/tr61/tr61-deprem-arsivi-task-result.json",
                hazard_json_path=path, hazard_csv_path=Path(tmp) / "haz.csv",
                faults_geojson_path=Path(tmp) / "faults.geojson",
                wait_sec=0, max_attempts=1, robots_checker=checker, sleep_fn=lambda _: None,
                kandilli_live_fetcher=lambda _: (1, "", "test"),
                afad_apiv2_fetcher=lambda _: (1, [], "test"),
            )
            self.assertEqual(acp_cekirdek.validate_agent_message(result, expected_seq=1), [])
            self.assertEqual(result["payload"]["status"], "success")
            saved = json.loads(path.read_text(encoding="utf-8"))
        used = result["payload"]["output"]["tehlike_kaynaklari"]
        return collect.called, used, saved["kaynaklar"], cached["kaynaklar"], fresh["kaynaklar"]

    def test_eski_tehlike_verisi_zincirde_yenilenir(self):
        called, used, saved, _, fresh = self._collect_with_hazard_age(13)
        self.assertTrue(called)
        self.assertEqual(used, fresh)
        self.assertEqual(saved, fresh)

    def test_taze_tehlike_verisi_icin_aga_cikilmaz(self):
        called, used, _, cached, _ = self._collect_with_hazard_age(5)
        self.assertFalse(called)
        self.assertEqual(used, cached)

    def test_eksik_yenileme_yerel_veriyi_ve_tarihi_degistirmez(self):
        for status in ("partial", "failed"):
            with self.subTest(status=status):
                called, used, saved, cached, _ = self._collect_with_hazard_age(20, status)
                self.assertTrue(called)
                self.assertEqual(used, cached)
                self.assertEqual(saved, cached)

    def test_eksik_ss_s1_veya_bos_fay_yenilemesi_dosyalari_degistirmez(self):
        """Gerçek toplayıcı çalışır, yalnızca ağ yanıtları taklit edilir."""
        import json
        import shutil
        import ajan1_tehlike

        source_dir = ROOT / "data/ajan1/tr61"
        faults = json.loads((source_dir / "tr61-diri-faylar.geojson").read_text(encoding="utf-8"))
        curve = [{"iml": 0.01, "poe": 0.9}, {"iml": 0.1, "poe": 0.3}, {"iml": 1.0, "poe": 0.001}]
        first = (ajan1_tehlike.TR61_DISTRICT_CATALOG[0]["enlem"], ajan1_tehlike.TR61_DISTRICT_CATALOG[0]["boylam"])
        cases = {
            "tam": (lambda la, lo, imt: True, faults, True),
            "ss ve s1 yok": (lambda la, lo, imt: imt == "PGA", faults, False),
            "ss yok": (lambda la, lo, imt: imt != "SA[0.20s]", faults, False),
            "tek ilçede s1 yok": (lambda la, lo, imt: (la, lo) != first or imt != "SA[1.00s]", faults, False),
            "fay listesi boş": (lambda la, lo, imt: True, {"type": "FeatureCollection", "features": []}, False),
        }
        for name, (available, gem, refreshed) in cases.items():
            with self.subTest(name), tempfile.TemporaryDirectory() as tmp:
                paths = [Path(tmp) / n for n in ("haz.json", "haz.csv", "faults.geojson")]
                cached = json.loads((source_dir / "tr61-ilce-tehlike.json").read_text(encoding="utf-8"))
                for source in cached["kaynaklar"]:
                    source["fetched_at"] = "2020-01-01T00:00:00Z"
                paths[0].write_text(json.dumps(cached), encoding="utf-8")
                shutil.copy(source_dir / "tr61-ilce-tehlike.csv", paths[1])
                shutil.copy(source_dir / "tr61-diri-faylar.geojson", paths[2])
                before = [p.read_bytes() for p in paths]
                now = ajan1_toplayici.utc_now_iso()
                with mock.patch.object(ajan1_tehlike, "_fetch_gem_geojson_http", return_value=(0, gem, "")), \
                        mock.patch.object(ajan1_tehlike, "_fetch_efehr_curve_http", side_effect=lambda la, lo, imt: (
                            (0, curve, "") if available(la, lo, imt) else (0, [], "boş"))), \
                        mock.patch.object(ajan1_tehlike, "AUTO_REFRESH_MAX_CONSECUTIVE_FAILURES", 1000):
                    result, _ = ajan1_arsiv.collect_region_archive(
                        include_live=True, full_refresh=False,
                        baseline_json_path=source_dir / "tr61-deprem-arsivi-task-result.json",
                        hazard_json_path=paths[0], hazard_csv_path=paths[1], faults_geojson_path=paths[2],
                        wait_sec=0, max_attempts=1, sleep_fn=lambda _: None,
                        robots_checker=mock.Mock(return_value=AccessDecision(AccessStatus.UNKNOWN, "HTTP 404", now)),
                        kandilli_live_fetcher=lambda _: (1, "", "test"),
                        afad_apiv2_fetcher=lambda _: (1, [], "test"),
                    )
                used = result["payload"]["output"]["tehlike_kaynaklari"]
                if refreshed:
                    self.assertNotEqual(used, cached["kaynaklar"])
                    self.assertEqual(json.loads(paths[0].read_text(encoding="utf-8"))["kaynaklar"], used)
                else:
                    self.assertEqual(used, cached["kaynaklar"])
                    self.assertEqual([p.read_bytes() for p in paths], before)

    def test_no_live_modunda_eski_veri_icin_aga_cikilmaz(self):
        called, used, _, cached, _ = self._collect_with_hazard_age(20, include_live=False)
        self.assertFalse(called)
        self.assertEqual(used, cached)

    def test_tehlike_tazelik_siniri(self):
        from datetime import datetime, timezone
        from ajan1_tehlike import hazard_needs_refresh

        now = datetime(2027, 1, 1, tzinfo=timezone.utc)
        ok = {"fetched_at": "2026-12-21T00:00:00Z"}
        for sources, expected in (
                ([ok], False), ([ok, {"fetched_at": "2026-12-20T00:00:00Z"}], True),
                ([{"fetched_at": "2027-01-02T00:00:00Z"}], True), ([{"fetched_at": "bozuk"}], True),
                ([{}], True), ([], True), (None, True)):
            with self.subTest(sources=sources):
                self.assertEqual(hazard_needs_refresh({"kaynaklar": sources}, now), expected)

    def test_otomatik_yenileme_sinirlari(self):
        import threading
        from ajan1_tehlike import AUTO_REFRESH_WORKERS, TR61_DISTRICT_CATALOG, bounded_efehr_fetcher

        keys = [(d["enlem"], d["boylam"], imt) for d in TR61_DISTRICT_CATALOG
                for imt in ("PGA", "SA[0.20s]", "SA[1.00s]")]
        good = (0, [{"iml": 0.1, "poe": 0.1}], "")

        with self.subTest("servis kapalıysa kalan istekler gönderilmez"):
            down = mock.Mock(side_effect=OSError("kapalı"))
            fetch = bounded_efehr_fetcher(down)
            self.assertTrue(all(fetch(*key)[0] == 1 for key in keys))
            self.assertLessEqual(down.call_count, 2 + AUTO_REFRESH_WORKERS)

        with self.subTest("geçici tek hata tekrar denenir"):
            flaky = mock.Mock(side_effect=[OSError("geçici")] + [good] * len(keys))
            fetch = bounded_efehr_fetcher(flaky)
            self.assertTrue(all(fetch(*key)[0] == 0 for key in keys))

        with self.subTest("süre dolunca istek gönderilmez"):
            up = mock.Mock(return_value=good)
            ticks = iter([0])
            fetch = bounded_efehr_fetcher(up, budget_sec=75, clock=lambda: next(ticks, 100))
            self.assertTrue(all(fetch(*key)[0] == 1 for key in keys))
            up.assert_not_called()

        with self.subTest("her eğri kendi ilçesine döner, eşzamanlılık sınırı aşılmaz"):
            lock, active, peak = threading.Lock(), 0, 0

            def echo(lat, lon, imt):
                nonlocal active, peak
                with lock:
                    active += 1
                    peak = max(peak, active)
                result = (0, [{"key": (lat, lon, imt)}], "")
                with lock:
                    active -= 1
                return result

            fetch = bounded_efehr_fetcher(echo)
            self.assertTrue(all(fetch(*key)[1][0]["key"] == key for key in keys))
            self.assertLessEqual(peak, AUTO_REFRESH_WORKERS)

    def test_varsayilan_akis_tr61_v3_ve_afad_secenegi(self):
        import json
        import acp_zincir

        for cfg_name in ("config.json", "config.example.json"):
            cfg = json.loads((ROOT / cfg_name).read_text(encoding="utf-8"))
            self.assertEqual(cfg["chain"]["default_source"], "tr61-arsiv")
            self.assertIs(cfg["chain"]["tr61_v3"], True)
            self.assertNotIn("tr61_v2", cfg["chain"])
            self.assertEqual(cfg["chain"]["max_records"], 20)

        args = acp_zincir.parse_args(["--source", "tr61-arsiv"])
        self.assertEqual(args.source, "tr61-arsiv")
        self.assertIsNone(args.tr61_v3)
        self.assertEqual(acp_zincir.parse_args(["--source", "afad"]).source, "afad")
        self.assertIs(acp_zincir.parse_args(["--no-tr61-v3"]).tr61_v3, False)
        self.assertIs(acp_zincir.parse_args(["--tr61-v2"]).tr61_v2, True)
        self.assertEqual(
            acp_zincir.parse_args(["--referans-policeler", "data/policeler-tr61.csv"]).referans_policeler,
            "data/policeler-tr61.csv",
        )

        arayuz_src = (ROOT / "src" / "arayuz.py").read_text(encoding="utf-8")
        self.assertIn('chain_cfg.get("default_source", "afad")', arayuz_src)
        self.assertNotIn("V2 · 2025 nüfusu", arayuz_src)
        self.assertIn("tr61_v3=use_v3", arayuz_src)
        self.assertIn("referans_policeler_path=", arayuz_src)
        for option in ('"tr61-arsiv"', '"afad"', '"kandilli"'):
            self.assertIn(option, arayuz_src)


if __name__ == "__main__":
    unittest.main()
