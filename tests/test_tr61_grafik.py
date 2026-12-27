"""EMİN SİGORTA — TR61 Kurumsal PDF SVG Grafikleri Test Paketi (#113)."""

from __future__ import annotations

import json
import re
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import tr61_grafik  # noqa: E402
from ajan1_tehlike import TR61_DISTRICT_CATALOG  # noqa: E402
from tr61_grafik import (  # noqa: E402
    AZAMI_YUKSEKLIK_INC,
    DEFAULT_RAPOR_PALETI,
    GRAFIK_GENISLIK_INC,
    HARITA_PUNTO,
    _district_map_label,
    _harita_olculeri,
    _label_box,
    _metin_genislikleri,
    _place_non_overlapping_labels,
    _rect_overlap_area,
    classify_coefficient,
    grafikleri_hazirla,
    katsayi_cubuk_grafigi_svg,
    normalize_chart_rows,
    tr61_ilce_haritasi_svg,
)


def _sample_43_mean_one_rows() -> list[dict]:
    """43 TR61 ilçesi için #112 formülüne benzer (1'in altı, 1,00 ve 1'in üstü) örnek katsayı listesi."""
    hazard_json = json.loads((ROOT / "data/ajan1/tr61/tr61-ilce-tehlike.json").read_text(encoding="utf-8"))
    ilceler = hazard_json["ilceler"]
    # Gerçekçi göreli risk skoru türetimi (ortalama ~48,5 -> katsayı = risk / ort)
    raw_risks = [
        20.0 + 95.0 * float(d["pga_475_g"]) + min(15.0, float(d["maks_buyukluk"]) * 1.6)
        for d in ilceler
    ]
    mean_risk = sum(raw_risks) / len(raw_risks)
    rows = []
    for d, r in zip(ilceler, raw_risks):
        rows.append({
            "il": d["il"],
            "il_anahtari": d["il_anahtari"],
            "ilce": d["ilce"],
            "ilce_anahtari": d["ilce_anahtari"],
            "risk_skoru": round(r, 1),
            "prim_katsayisi": round(r / mean_risk, 2),
        })
    return rows


class TestTr61SvgGrafikler(unittest.TestCase):
    def test_classify_coefficient_boundaries(self):
        self.assertEqual(classify_coefficient(0.69), "alt")
        self.assertEqual(classify_coefficient(0.99), "alt")
        self.assertEqual(classify_coefficient(1.00), "orta")
        self.assertEqual(classify_coefficient(1.004), "orta")
        self.assertEqual(classify_coefficient(1.01), "ust")
        self.assertEqual(classify_coefficient(1.26), "ust")

    def test_coordinate_enrichment_from_catalog(self):
        minimal = [
            {"il_anahtari": "ANTALYA", "ilce_anahtari": "GAZIPASA", "prim_katsayisi": 0.69, "risk_skoru": 33.3},
            {"il_anahtari": "BURDUR", "ilce_anahtari": "MERKEZ", "prim_katsayisi": 1.26, "risk_skoru": 61.2},
        ]
        norm = normalize_chart_rows(minimal)
        self.assertEqual(len(norm), 2)
        self.assertEqual(norm[0]["ilce"], "Gazipaşa")
        self.assertAlmostEqual(norm[0]["enlem"], 36.2694, places=3)
        self.assertAlmostEqual(norm[1]["boylam"], 30.2908, places=3)

    def test_full_43_districts_bar_and_map_svg(self):
        rows = _sample_43_mean_one_rows()
        with tempfile.TemporaryDirectory() as tmp:
            sonuc = grafikleri_hazirla(rows, cikti_dizini=Path(tmp))
            cubuk_svg = sonuc["cubuk_svg"]
            harita_svg = sonuc["harita_svg"]

            # Geçerli XML/SVG kontrolü
            root_bar = ET.fromstring(cubuk_svg)
            root_map = ET.fromstring(harita_svg)
            self.assertTrue(root_bar.tag.endswith("svg"))
            self.assertTrue(root_map.tag.endswith("svg"))

            # Hem 1'in altı hem 1'in üstü ayrı kurumsal renklerde mevcut
            self.assertGreater(sonuc["ozet"]["alt"], 0)
            self.assertGreater(sonuc["ozet"]["ust"], 0)
            self.assertIn(DEFAULT_RAPOR_PALETI["alt"].lower(), cubuk_svg.lower())
            self.assertIn(DEFAULT_RAPOR_PALETI["ust"].lower(), cubuk_svg.lower())
            self.assertIn(DEFAULT_RAPOR_PALETI["alt"].lower(), harita_svg.lower())
            self.assertIn(DEFAULT_RAPOR_PALETI["ust"].lower(), harita_svg.lower())

            # Türkçe karakterler bozulmadan SVG içinde yer alıyor
            for tr_name in ("Şarkikaraağaç", "Döşemealtı", "Gölhisar", "Eğirdir", "Gazipaşa"):
                self.assertIn(tr_name, cubuk_svg)
                self.assertIn(tr_name, harita_svg)

            # Dosyalar BOM'suz UTF-8 kaydedildi
            cubuk_path = Path(sonuc["cubuk_svg_yolu"])
            harita_path = Path(sonuc["harita_svg_yolu"])
            self.assertTrue(cubuk_path.exists() and cubuk_path.stat().st_size > 1000)
            self.assertTrue(harita_path.exists() and harita_path.stat().st_size > 1000)
            self.assertFalse(cubuk_path.read_bytes().startswith(b"\xef\xbb\xbf"))
            self.assertFalse(harita_path.read_bytes().startswith(b"\xef\xbb\xbf"))

    def test_single_district_subset_renders_cleanly(self):
        single = [
            {
                "il": "Antalya",
                "il_anahtari": "ANTALYA",
                "ilce": "Gazipaşa",
                "ilce_anahtari": "GAZIPASA",
                "risk_skoru": 33.3,
                "prim_katsayisi": 0.69,
            }
        ]
        cubuk_svg = katsayi_cubuk_grafigi_svg(single)
        harita_svg = tr61_ilce_haritasi_svg(single)
        ET.fromstring(cubuk_svg)
        ET.fromstring(harita_svg)
        self.assertIn("Gazipaşa", cubuk_svg)
        self.assertIn("Gazipaşa", harita_svg)
        self.assertIn("0,69", cubuk_svg)
        self.assertIn("Kapsam dışı TR61 ilçesi", harita_svg)

    def test_single_province_subset_and_custom_palette(self):
        burdur = [
            {
                "il": d["il"],
                "il_anahtari": d["il_anahtari"],
                "ilce": d["ilce"],
                "ilce_anahtari": d["ilce_anahtari"],
                "prim_katsayisi": 0.90 if i % 3 == 0 else (1.00 if i % 3 == 1 else 1.22),
            }
            for i, d in enumerate(TR61_DISTRICT_CATALOG)
            if d["il_anahtari"] == "BURDUR"
        ]
        custom = {"alt": "#0D9488", "ust": "#B91C1C", "ana": "#0F172A"}
        cubuk_svg = katsayi_cubuk_grafigi_svg(burdur, palet=custom)
        harita_svg = tr61_ilce_haritasi_svg(burdur, palet=custom)
        ET.fromstring(cubuk_svg)
        ET.fromstring(harita_svg)
        self.assertIn("#0d9488", cubuk_svg.lower())
        self.assertIn("#b91c1c", cubuk_svg.lower())
        self.assertIn("#0d9488", harita_svg.lower())
        self.assertIn("#b91c1c", harita_svg.lower())

    def test_map_labels_have_zero_overlap_and_stay_within_bounds(self):
        """43 ilçe haritasında gerçek metin kutuları çakışmamalı ve eksen içinde kalmalıdır (#113)."""
        rows = normalize_chart_rows(_sample_43_mean_one_rows())
        olcu = _harita_olculeri()
        x_min, x_max, y_min, y_max = (olcu[k] for k in ("x_min", "x_max", "y_min", "y_max"))
        etiketler = [_district_map_label(r) for r in rows]
        genislikler = _metin_genislikleri(etiketler, HARITA_PUNTO, kalin=False)
        positions = _place_non_overlapping_labels(
            rows,
            x_max - x_min,
            y_max - y_min,
            labels=etiketler,
            bounds=(x_min, x_max, y_min, y_max),
            font_sz=HARITA_PUNTO,
            pt_per_lon=olcu["pt_per_lon"],
            pt_per_lat=olcu["pt_per_lat"],
            genislikler_pt=genislikler,
        )
        self.assertEqual(len(positions), 43)

        h_deg = (1.3 * HARITA_PUNTO) / olcu["pt_per_lat"]
        boxes = []
        for txt, w_pt, (lx, ly, ha) in zip(etiketler, genislikler, positions):
            w_deg = (w_pt + 0.3 * HARITA_PUNTO) / olcu["pt_per_lon"]
            box = _label_box(lx, ly, w_deg, h_deg, ha)
            self.assertGreaterEqual(box[0], x_min, f"{txt} sol sınırdan taştı")
            self.assertLessEqual(box[2], x_max, f"{txt} sağ sınırdan taştı")
            self.assertGreaterEqual(box[1], y_min, f"{txt} alt sınırdan taştı")
            self.assertLessEqual(box[3], y_max, f"{txt} üst sınırdan taştı")
            boxes.append((txt, box))

        for i in range(len(boxes)):
            for j in range(i + 1, len(boxes)):
                ov = _rect_overlap_area(boxes[i][1], boxes[j][1])
                self.assertEqual(ov, 0.0, f"Etiket çakışması: {boxes[i][0]} <-> {boxes[j][0]}")

        # Gerçek SVG çıktısı da tüm 43 ilçe etiketini içermeli
        svg_out = tr61_ilce_haritasi_svg(rows)
        ET.fromstring(svg_out)
        for txt in ("Korkuteli", "Döşemealtı", "Elmalı", "Konyaaltı", "Kepez", "Gölhisar"):
            self.assertIn(txt, svg_out)

    def test_charts_are_drawn_at_print_size_with_readable_text(self):
        """Grafik sayfadaki boyutunda çizilir (küçültülmez) ve en küçük yazısı 8 puntodur (#113)."""
        rows = _sample_43_mean_one_rows()
        for n in (1, 3, 11, 43):
            for uret in (katsayi_cubuk_grafigi_svg, tr61_ilce_haritasi_svg):
                with self.subTest(ilce=n, grafik=uret.__name__):
                    svg = uret(rows[:n])
                    kok = ET.fromstring(svg)
                    self.assertAlmostEqual(float(kok.get("width").rstrip("pt")), GRAFIK_GENISLIK_INC * 72, delta=0.5)
                    self.assertLessEqual(float(kok.get("height").rstrip("pt")), AZAMI_YUKSEKLIK_INC * 72 + 0.5)
                    boylar = [float(b) for b in re.findall(r"font(?:-size)?:[^;\"]*?([\d.]+)px", svg)]
                    self.assertTrue(boylar)
                    self.assertGreaterEqual(min(boylar), 8.0)

    def test_bar_header_texts_do_not_overlap_for_few_districts(self):
        """Alt başlık, lejant ve çubuk alanı ilçe sayısından bağımsız olarak üst üste binmez (#113)."""
        from matplotlib.backends.backend_agg import FigureCanvasAgg

        rows = _sample_43_mean_one_rows()
        for n in (1, 2, 6, 7, 21, 43):
            yakalanan = []
            with mock.patch.object(tr61_grafik, "_figure_to_svg", side_effect=lambda fig, rc: yakalanan.append(fig) or ""):
                katsayi_cubuk_grafigi_svg(rows[:n])
            fig = yakalanan[0]
            cizici = FigureCanvasAgg(fig).get_renderer()
            kutular = [t.get_window_extent(cizici) for t in fig.texts]
            kutular += [fig.legends[0].get_window_extent(cizici), fig.axes[0].get_window_extent(cizici)]
            for ust, alt in zip(kutular, kutular[1:]):
                with self.subTest(ilce=n):
                    self.assertGreaterEqual(ust.y0, alt.y1)

    def test_empty_input_raises(self):
        with self.assertRaises(ValueError):
            katsayi_cubuk_grafigi_svg([])
        with self.assertRaises(ValueError):
            tr61_ilce_haritasi_svg([])


if __name__ == "__main__":
    unittest.main()
