"""Ajan 1 — TR61 (Antalya, Isparta, Burdur) 43 ilçe diri fay ve ESHM20 PGA sismik tehlike testleri."""

from __future__ import annotations

import csv
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import ajan1_tehlike  # noqa: E402
import ajan1_toplayici  # noqa: E402
from ajan1_sources.base import AccessDecision, AccessStatus  # noqa: E402


class Ajan1Tr61HazardTests(unittest.TestCase):
    def test_official_catalog_has_43_unique_tr61_districts(self):
        self.assertEqual(len(ajan1_tehlike.TR61_DISTRICT_CATALOG), 43)
        by_il: dict[str, int] = {}
        keys = set()
        for d in ajan1_tehlike.TR61_DISTRICT_CATALOG:
            by_il[d["il_anahtari"]] = by_il.get(d["il_anahtari"], 0) + 1
            key = (d["il_anahtari"], d["ilce_anahtari"])
            self.assertNotIn(key, keys)
            keys.add(key)
            self.assertTrue(35.8 <= d["enlem"] <= 38.7)
            self.assertTrue(29.0 <= d["boylam"] <= 32.8)
        self.assertEqual(by_il, {"ANTALYA": 19, "BURDUR": 11, "ISPARTA": 13})

    def test_resolve_tr61_district_normalization_and_non_fabrication(self):
        self.assertEqual(
            ajan1_tehlike.resolve_tr61_district("BURDUR", "HALICILAR", trailing_hyphen_merkez=True),
            ("Merkez", "MERKEZ", True),
        )
        self.assertEqual(
            ajan1_tehlike.resolve_tr61_district("ISPARTA", "KAYIKOY", trailing_hyphen_merkez=True),
            ("Merkez", "MERKEZ", True),
        )
        self.assertEqual(
            ajan1_tehlike.resolve_tr61_district("ANTALYA", "KALE"),
            ("Demre", "DEMRE", True),
        )
        self.assertEqual(
            ajan1_tehlike.resolve_tr61_district("ISPARTA", "SARKI KARAAGAC"),
            ("Şarkikaraağaç", "SARKIKARAAGAC", True),
        )
        self.assertEqual(
            ajan1_tehlike.resolve_tr61_district("ANTALYA", "DOSEMEALTI"),
            ("Döşemealtı", "DOSEMEALTI", True),
        )
        # Antalya büyükşehir olduğu için genel "Merkez" uydurularak bir ilçeye atanmaz
        self.assertEqual(
            ajan1_tehlike.resolve_tr61_district("ANTALYA", "Merkez"),
            ("Merkez", "MERKEZ", False),
        )

    def test_parse_gem_tuple(self):
        self.assertAlmostEqual(ajan1_tehlike.parse_gem_tuple("(1.5,0.0001,3.0427)"), 1.5)
        self.assertAlmostEqual(ajan1_tehlike.parse_gem_tuple("(,0.4,1.6)"), 1.0)
        self.assertIsNone(ajan1_tehlike.parse_gem_tuple(None))
        self.assertIsNone(ajan1_tehlike.parse_gem_tuple("(,,)"))

    def test_distance_and_fault_metrics(self):
        self.assertAlmostEqual(ajan1_tehlike.haversine_km(37.72, 30.29, 37.72, 30.29), 0.0, places=5)
        # Nokta tam segment üzerinde -> mesafe ~0 km
        d_on = ajan1_tehlike.point_to_segment_distance_km(37.70, 30.30, 37.70, 30.20, 37.70, 30.40)
        self.assertLess(d_on, 0.05)

        raw_gj = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "properties": {"catalog_id": "ME_TRCS_BURDUR", "slip_type": "Normal", "net_slip_rate": "(1.5,0.5,2.5)"},
                    "geometry": {"type": "LineString", "coordinates": [[30.20, 37.72], [30.40, 37.72]]},
                },
                {
                    "type": "Feature",
                    "properties": {"catalog_id": "ME_OUTSIDE", "slip_type": "Dextral", "net_slip_rate": "(20.0,15.0,25.0)"},
                    "geometry": {"type": "LineString", "coordinates": [[40.0, 41.0], [41.0, 41.0]]},
                },
            ],
        }
        fc = ajan1_tehlike.extract_tr61_faults(raw_gj)
        self.assertEqual(len(fc["features"]), 1)
        self.assertEqual(fc["features"][0]["properties"]["fault_id"], "ME_TRCS_BURDUR")

        metrics = ajan1_tehlike.compute_district_fault_metrics(37.7203, 30.2908, fc)
        self.assertLess(metrics["en_yakin_fay_km"], 0.1)
        self.assertEqual(metrics["en_yakin_fay_id"], "ME_TRCS_BURDUR")
        self.assertEqual(metrics["en_yakin_fay_turu"], "Normal")
        self.assertAlmostEqual(metrics["en_yakin_fay_kayma_hizi_mm_yil"], 1.5)
        self.assertEqual(metrics["fay_sayisi_10km"], 1)
        self.assertEqual(metrics["fay_sayisi_25km"], 1)

    def test_interpolate_hazard_poe_and_classification(self):
        pts = [
            {"iml": 0.05, "poe": 0.80},
            {"iml": 0.10, "poe": 0.50},
            {"iml": 0.25, "poe": 0.15},
            {"iml": 0.40, "poe": 0.05},
            {"iml": 0.80, "poe": 0.01},
        ]
        pga_475 = ajan1_tehlike.interpolate_hazard_poe(pts, 0.10)
        pga_2475 = ajan1_tehlike.interpolate_hazard_poe(pts, 0.02)
        pga_72 = ajan1_tehlike.interpolate_hazard_poe(pts, 0.50)
        self.assertIsNotNone(pga_475)
        self.assertTrue(0.25 < pga_475 < 0.40)
        self.assertTrue(0.40 < pga_2475 < 0.80)
        self.assertAlmostEqual(pga_72, 0.10, places=4)
        self.assertEqual(ajan1_tehlike.classify_pga_hazard(0.32), "Çok Yüksek")
        self.assertEqual(ajan1_tehlike.classify_pga_hazard(0.22), "Yüksek")
        self.assertEqual(ajan1_tehlike.classify_pga_hazard(0.14), "Orta")
        self.assertEqual(ajan1_tehlike.classify_pga_hazard(0.06), "Düşük")
        self.assertEqual(ajan1_tehlike.classify_pga_hazard(None), "Bilinmiyor")

    def test_aggregate_district_earthquakes(self):
        recs = [
            {"il_anahtari": "BURDUR", "ilce": "Merkez", "ilce_anahtari": "MERKEZ", "buyukluk": 6.9, "derinlik_km": 14.0, "olay_zamani": "1914-10-03T22:07:02Z"},
            {"il_anahtari": "BURDUR", "ilce": "Merkez", "ilce_anahtari": "MERKEZ", "buyukluk": 3.5, "derinlik_km": 10.0, "olay_zamani": "2025-05-01T10:00:00Z"},
        ]
        stats = ajan1_tehlike.aggregate_district_earthquakes(
            recs,
            reference_now=datetime(2026, 12, 18, tzinfo=timezone.utc),
        )
        burdur = stats[("BURDUR", "MERKEZ")]
        self.assertEqual(burdur["deprem_sayisi"], 2)
        self.assertEqual(burdur["m3_ustu_sayisi"], 2)
        self.assertEqual(burdur["m5_ustu_sayisi"], 1)
        self.assertEqual(burdur["maks_buyukluk"], 6.9)
        self.assertEqual(burdur["son_10_yil_deprem_sayisi"], 1)
        self.assertGreater(burdur["toplam_sismik_enerji_log10"], 15.0)

    def test_collect_tr61_hazard_fail_closed_when_robots_denied(self):
        now = ajan1_toplayici.utc_now_iso()
        checker = mock.Mock(return_value=AccessDecision(AccessStatus.DENIED, "Disallow: /", now))
        gem_fetcher = mock.Mock(side_effect=AssertionError("DENIED iken GEM çağrılmamalı"))
        efehr_fetcher = mock.Mock(side_effect=AssertionError("DENIED iken EFEHR çağrılmamalı"))
        paket, fc = ajan1_tehlike.collect_tr61_hazard_and_faults(
            robots_checker=checker,
            gem_fetcher=gem_fetcher,
            efehr_fetcher=efehr_fetcher,
            sleep_fn=lambda _: None,
        )
        gem_fetcher.assert_not_called()
        efehr_fetcher.assert_not_called()
        self.assertEqual(paket["status"], "failed")
        self.assertEqual(len(fc["features"]), 0)
        self.assertEqual(paket["ilce_sayisi"], 43)

    def test_collect_tr61_hazard_offline_success_and_csv(self):
        now = ajan1_toplayici.utc_now_iso()
        checker = mock.Mock(return_value=AccessDecision(AccessStatus.UNKNOWN, "HTTP 404", now))
        fake_gj = {
            "type": "FeatureCollection",
            "features": [{
                "type": "Feature",
                "properties": {"catalog_id": "ME_TRCS_01", "slip_type": "Sinistral-Normal", "net_slip_rate": "(0.8,0.2,1.4)"},
                "geometry": {"type": "LineString", "coordinates": [[30.25, 37.70], [30.35, 37.75]]},
            }],
        }
        fake_pts = [
            {"iml": 0.08, "poe": 0.50},
            {"iml": 0.28, "poe": 0.10},
            {"iml": 0.65, "poe": 0.02},
        ]
        paket, fc = ajan1_tehlike.collect_tr61_hazard_and_faults(
            wait_sec=0,
            robots_checker=checker,
            gem_fetcher=lambda: (0, fake_gj, ""),
            efehr_fetcher=lambda lat, lon, imt: (0, fake_pts, ""),
            sleep_fn=lambda _: None,
        )
        self.assertEqual(paket["status"], "success")
        self.assertEqual(paket["ilce_sayisi"], 43)
        self.assertEqual(len(fc["features"]), 1)
        self.assertEqual(paket["pga_475_ozet_g"]["ort"], 0.28)

        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "tr61_haz.csv"
            ajan1_tehlike.write_hazard_csv(paket["ilceler"], csv_path)
            with csv_path.open("r", encoding="utf-8", newline="") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(len(rows), 43)
            self.assertEqual(rows[0]["tehlike_sinifi"], "Yüksek")
        self.assertIn("birimler", paket)
        self.assertEqual(paket["birimler"]["en_yakin_fay_km"], "km")
        self.assertEqual(paket["birimler"]["deprem_sayisi"], "adet")

    def test_committed_tr61_hazard_and_task_result_completeness_issue_111(self):
        """Issue #111: 43 ilçede fay uzaklığı, deprem sayısı, en büyük deprem ve birimler eksiksiz ulaşır."""
        import json

        hz_data = json.loads((ROOT / "data/ajan1/tr61/tr61-ilce-tehlike.json").read_text(encoding="utf-8"))
        tr_data = json.loads((ROOT / "data/ajan1/tr61/tr61-deprem-arsivi-task-result.json").read_text(encoding="utf-8"))
        tr_out = tr_data["payload"]["output"]

        hz_errors = ajan1_tehlike.validate_tr61_district_hazard_completeness(
            hz_data["ilceler"], hz_data.get("birimler")
        )
        tr_errors = ajan1_tehlike.validate_tr61_district_hazard_completeness(
            tr_out["ilce_tehlike_ozeti"], tr_out.get("ilce_tehlike_birimleri")
        )
        self.assertEqual(hz_errors, [])
        self.assertEqual(tr_errors, [])

        # Örnek olarak Burdur Merkez (1914 6.9 Ms) ve Gazipaşa doğrulaması
        by_key = {(r["il_anahtari"], r["ilce_anahtari"]): r for r in tr_out["ilce_tehlike_ozeti"]}
        self.assertEqual(by_key[("BURDUR", "MERKEZ")]["maks_buyukluk"], 6.9)
        self.assertEqual(by_key[("BURDUR", "MERKEZ")]["maks_buyukluk_turu"], "Ms")
        self.assertIsNotNone(by_key[("ANTALYA", "GAZIPASA")]["en_yakin_fay_km"])
        self.assertGreater(by_key[("ANTALYA", "GAZIPASA")]["deprem_sayisi"], 0)

        # Eksik alan/birim yakalama testi
        broken = [dict(r) for r in hz_data["ilceler"]]
        broken[0]["en_yakin_fay_km"] = None
        broken[1]["maks_buyukluk_turu"] = ""
        errs = ajan1_tehlike.validate_tr61_district_hazard_completeness(broken, {"en_yakin_fay_km": ""})
        self.assertTrue(any("en_yakin_fay_km" in e for e in errs))
        self.assertTrue(any("maks_buyukluk_turu" in e for e in errs))
        self.assertTrue(any("birimler.en_yakin_fay_km" in e for e in errs))


if __name__ == "__main__":
    unittest.main()
