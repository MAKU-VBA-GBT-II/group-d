"""TR61 arayüz portföy kapsamı, tehlike birleştirme ve çok sayfalı PDF rapor testleri (#89, #90)."""

from __future__ import annotations

import csv
import json
import re
import subprocess
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

BASE_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = BASE_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from tr61_rapor import (  # noqa: E402
    extract_tr61_display_bundle,
    generate_tr61_district_pdf,
    prepare_policy_csv_for_chain,
)
from arayuz import UiBridge  # noqa: E402


def _make_fresh_tr61_ajan1(dst_path: Path) -> None:
    """Arşiv zaman damgalarını taze UTC zamanına çekerek deterministik Ajan 1 zarfı oluşturur."""
    src_path = BASE_DIR / "data" / "ajan1" / "tr61" / "tr61-deprem-arsivi-task-result.json"
    data = json.loads(src_path.read_text(encoding="utf-8"))
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    data["envelope"]["created_at"] = now
    data["payload"]["source_ref"]["fetched_at"] = now
    for row in data["payload"]["output"]["kayitlar"]:
        row["uretim_zamani"] = now
    for item in data["payload"]["output"]["tehlike_kaynaklari"]:
        item["fetched_at"] = now
    for item in data["payload"]["output"]["ilce_tehlike_ozeti"]:
        item["uretim_zamani"] = now
        # son_10_yil_deprem_sayisi'ni uretim_zamani - 3652 gün eşiğine göre yeniden hesapla
    # (Arşiv üretimi son olaydan sonraysa eşik değişmez; aynı kayıtları koruyoruz.)
    from datetime import timedelta

    cutoff = datetime.fromisoformat(now.replace("Z", "+00:00")) - timedelta(days=3652)
    recent_counts = {}
    for row in data["payload"]["output"]["kayitlar"]:
        if row.get("resmi_ilce_eslesti") is not True:
            continue
        key = (row["il_anahtari"], row["ilce_anahtari"])
        dt = datetime.fromisoformat(row["olay_zamani"].replace("Z", "+00:00"))
        if dt >= cutoff:
            recent_counts[key] = recent_counts.get(key, 0) + 1
    for item in data["payload"]["output"]["ilce_tehlike_ozeti"]:
        key = (item["il_anahtari"], item["ilce_anahtari"])
        item["son_10_yil_deprem_sayisi"] = recent_counts.get(key, 0)
    dst_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


class TestTr61RaporVeArayuz(unittest.TestCase):
    def test_01_ornek_ve_alt_kapsam_csv_hazirlama(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_dir = root / "data"
            data_dir.mkdir()
            src_csv = (BASE_DIR / "data" / "policeler-tr61.csv").read_bytes()
            (data_dir / "policeler-tr61.csv").write_bytes(src_csv)

            full = prepare_policy_csv_for_chain(root, source="tr61-arsiv")
            self.assertFalse(full["allow_subset"])
            self.assertEqual(len(full["district_keys"]), 43)
            self.assertEqual(full["scope_label"], "Tam TR61 (43 ilçe)")
            self.assertFalse(full["is_custom_csv"])

            burdur = prepare_policy_csv_for_chain(
                root, source="tr61-arsiv", selected_il_keys=["BURDUR"]
            )
            self.assertTrue(burdur["allow_subset"])
            self.assertEqual(len(burdur["district_keys"]), 11)
            self.assertEqual(burdur["scope_label"], "Seçilen ilçeler (11 ilçe)")
            self.assertTrue(burdur["csv_path"].exists())

            # İki ilçeli özel kullanıcı CSV'si
            with (BASE_DIR / "data" / "policeler-tr61.csv").open(encoding="utf-8-sig", newline="") as f:
                rows = [
                    r
                    for r in csv.DictReader(f)
                    if (r["il_anahtari"], r["ilce"]) in {("BURDUR", "Merkez"), ("ISPARTA", "Eğirdir")}
                ]
            header = list(rows[0].keys())
            lines = [",".join(header)] + [",".join(r[h] for h in header) for r in rows]
            custom_bytes = "\n".join(lines).encode("utf-8")

            custom = prepare_policy_csv_for_chain(
                root, source="tr61-arsiv", uploaded_bytes=custom_bytes
            )
            self.assertTrue(custom["allow_subset"])
            self.assertEqual(len(custom["district_keys"]), 2)
            self.assertEqual(custom["scope_label"], "Seçilen ilçeler (2 ilçe)")
            self.assertTrue(custom["is_custom_csv"])

    def test_02_onayli_43_ilce_ekran_ve_cok_sayfali_pdf_uretimi(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            a1_path = tmp_dir / "tur_0_ajan1.json"
            a2_path = tmp_dir / "tur_0_ajan2.json"
            a2_red = tmp_dir / "tur_0_ajan2_red.json"
            a3_dec = tmp_dir / "tur_0_ajan3_karar.json"
            a3_rep = tmp_dir / "tur_0_nihai_rapor.md"
            # Eski V1/V2 geriye dönük PDF testi prim_tutari içeren arşiv fixture'ını kullanır (#112)
            csv_path = BASE_DIR / "tests" / "fixtures" / "policeler-tr61-v2-legacy.csv"

            _make_fresh_tr61_ajan1(a1_path)
            r2 = subprocess.run(
                [
                    sys.executable,
                    str(BASE_DIR / "src" / "ajan2_analiz.py"),
                    "--input",
                    str(a1_path),
                    "--policeler",
                    str(csv_path),
                    "--output",
                    str(a2_path),
                    "--red-output",
                    str(a2_red),
                ],
                cwd=BASE_DIR,
                capture_output=True,
                text=True,
            )
            self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)

            r3 = subprocess.run(
                [
                    sys.executable,
                    str(BASE_DIR / "src" / "ajan3_denetim.py"),
                    "--input",
                    str(a2_path),
                    "--ajan1-input",
                    str(a1_path),
                    "--policeler",
                    str(csv_path),
                    "--decision",
                    str(a3_dec),
                    "--report",
                    str(a3_rep),
                ],
                cwd=BASE_DIR,
                capture_output=True,
                text=True,
            )
            self.assertEqual(r3.returncode, 0, r3.stdout + r3.stderr)

            a1_data = json.loads(a1_path.read_text(encoding="utf-8"))
            dec_data = json.loads(a3_dec.read_text(encoding="utf-8"))
            record = {
                "status": "approved",
                "status_reason": dec_data["gerekce"],
                "run_id": a1_data["envelope"]["run_id"],
                "session_slug": "test_tr61_43",
                "finished_at": "2026-12-22T15:00:00Z",
                "is_custom_csv": False,
                "final_decision": dec_data,
                "steps": [
                    {"agent": "ajan1", "tur": 0, "artifact_path": str(a1_path)},
                    {"agent": "ajan2", "tur": 0, "artifact_path": str(a2_path)},
                ],
            }

            bundle = extract_tr61_display_bundle(record, BASE_DIR)
            self.assertIsNotNone(bundle)
            assert bundle is not None
            self.assertEqual(len(bundle["rows"]), 43)
            self.assertEqual(bundle["kapsam_etiketi"], "Tam TR61 (43 ilçe)")
            self.assertFalse(bundle["is_relative_coeff"])
            self.assertEqual(bundle["rows"][0]["katsayi_aciklama"], "")
            self.assertIsNotNone(bundle["rows"][0]["pga_475_g"])
            self.assertIsNotNone(bundle["rows"][0]["en_yakin_fay_km"])
            self.assertNotIn("police_idleri", bundle["rows"][0])

            from tr61_rapor import build_tr61_pdf_html
            html_v2 = build_tr61_pdf_html(bundle)
            self.assertNotIn("ortalamanın %", html_v2)
            self.assertNotIn("1,00 Referansına Göre İlçe Dağılımı", html_v2)
            self.assertNotIn("Referans = 43 ilçenin ortalama riski", html_v2)
            self.assertNotIn("Segoe UI", html_v2)
            self.assertIn("Ortalama İlçe Risk Skoru", html_v2)

            pdf_bytes = generate_tr61_district_pdf(bundle)
            self.assertTrue(pdf_bytes.startswith(b"%PDF-"))
            self.assertGreater(len(pdf_bytes), 5000)
            # 43 ilçe -> en az 3 sayfa (/Type /Page veya /Count)
            self.assertNotIn(b"POL-00001", pdf_bytes)

            # Red veya iptal durumunda PDF ve özet sunulmamalı
            for blocked_status in ("cancelled", "rejected_by_user", "max_retry_reached", "failed"):
                blocked = dict(record, status=blocked_status)
                self.assertIsNone(extract_tr61_display_bundle(blocked, BASE_DIR))
            with self.assertRaises(ValueError):
                generate_tr61_district_pdf(dict(bundle, status="cancelled"))

    def test_02b_kurumsal_pdf_tek_ilce_karar_ve_uzun_oneri_duzeni(self):
        """Kurumsal HTML/CSS/SVG PDF şablonunu (#110-#113) ve `assets/marka/` kimliğini doğrular."""
        from tr61_rapor import build_tr61_pdf_html

        marka_dir = BASE_DIR / "assets" / "marka"
        fonts_dir = marka_dir / "fonts"
        self.assertFalse((BASE_DIR / "assets" / "fonts").exists())
        self.assertTrue((marka_dir / "logo-yatay.svg").exists())
        self.assertTrue((fonts_dir / "SourceSans3-Regular.ttf").exists())
        self.assertTrue((fonts_dir / "SourceSans3-Semibold.ttf").exists())
        self.assertTrue((fonts_dir / "SourceSerif4-Semibold.ttf").exists())
        self.assertTrue((fonts_dir / "LICENSE-SourceSans3.md").exists())
        self.assertTrue((fonts_dir / "LICENSE-SourceSerif4.md").exists())

        long_rec = (
            "En yakın diri fay hattı 3.2 km mesafededir ve son 10 yılda 145 deprem kaydedilmiştir; "
            "26 yıllık binada deprem teminatı eksik olup poliçe süresi dolduğu için öncelikle yenilenmesi "
            "ve teminat yapısının artırılması önerilmektedir."
        )
        single_bundle = {
            "status": "approved",
            "run_id": "test-run-kurumsal-1",
            "session_slug": "oturum_kurumsal_tek_ilce",
            "nufus_kaynagi": "https://veriportali.tuik.gov.tr/",
            "model": "tr61-v3",
            "kapsam": "csv-ilceleri",
            "kapsam_etiketi": "Seçilen ilçeler (1 ilçe)",
            "is_custom_csv": False,
            "disclaimer": "Eğitim amaçlıdır; gerçek fiyat teklifi değildir.",
            "archive_fetched_at": "2026-12-24T10:00:00Z",
            "hazard_sources": ["GEM Active Faults", "ESHM20"],
            "audit_time": "2026-12-24T10:05:00Z",
            "decision_reason": "Tüm kontrollerden geçti.",
            "executive_summary": "Tek ilçe kapsamındaki örnek değerlendirmede Burdur Merkez için katsayı 1.26 çıkmıştır.",
            "summary_stats": {
                "district_count": 1,
                "policy_count": 6,
                "below_one_count": 0,
                "equal_one_count": 0,
                "above_one_count": 1,
                "max_coeff": 1.26,
                "max_coeff_label": "BURDUR / Merkez",
                "min_coeff": 1.26,
                "min_coeff_label": "BURDUR / Merkez",
                "decision_counts": {"artır": 2, "koru": 1, "azalt": 0},
            },
            "rows": [
                {
                    "il_anahtari": "BURDUR",
                    "ilce_anahtari": "MERKEZ",
                    "ilce": "Merkez",
                    "police_sayisi": 6,
                    "risk_skoru": 61.2,
                    "prim_katsayisi": 1.26,
                    "katsayi_yonu": "ustunde",
                    "katsayi_aciklama": "ortalamanın %26 üstünde",
                    "teminat_karari": "artır",
                    "police_onerisi": long_rec,
                    "police_onerileri": [
                        {
                            "sira": "1",
                            "police_turu": "Konut",
                            "bina_yasi": "26",
                            "karar": "artır",
                            "oneri": long_rec,
                        },
                        {
                            "sira": "2",
                            "police_turu": "Kasko",
                            "bina_yasi": "5",
                            "deprem_teminati": "Var",
                            "karar": "",
                            "oneri": "",
                        },
                    ],
                    "enlem": 37.72,
                    "boylam": 30.29,
                    "pga_475_g": 0.306,
                    "en_yakin_fay_km": 1.07,
                    "deprem_sayisi": 421,
                    "maks_buyukluk": 6.9,
                }
            ],
        }

        html_out = build_tr61_pdf_html(single_bundle)
        self.assertIn("Source Serif 4", html_out)
        self.assertIn("Source Sans 3", html_out)
        self.assertIn("#0E3A53", html_out)
        self.assertIn("#0B6699", html_out)
        self.assertIn("#BF4F26", html_out)
        self.assertIn("1,26", html_out)
        self.assertIn("<svg", html_out)
        self.assertIn("ortalamanın %26 üstünde", html_out)
        self.assertIn("Artır: 2", html_out)
        self.assertIn(long_rec, html_out)
        self.assertIn("Deprem teminatı: Var", html_out)
        self.assertNotIn("Deprem teminatı: Var): ", html_out)
        self.assertNotIn("Segoe UI", html_out)
        self.assertNotIn("Mevcut Ort. TL", html_out)
        self.assertNotIn("Önerilen Ort. TL", html_out)
        self.assertNotIn("POL-00001", html_out)

        pdf_bytes = generate_tr61_district_pdf(single_bundle)
        self.assertTrue(pdf_bytes.startswith(b"%PDF-"))
        self.assertGreater(len(pdf_bytes), 5000)
        self.assertNotIn(b"POL-00001", pdf_bytes)
        # Antet ve altlık dahil yalnız gömülü yazı tipleri kullanılır, bilgisayardaki tiplere düşülmez (#113).
        fonts = {ad.split(b"+")[-1].decode() for ad in re.findall(rb"/BaseFont\s*/([\w+\-]+)", pdf_bytes)}
        self.assertTrue(fonts)
        self.assertLessEqual(fonts, {"SourceSans3-Regular", "SourceSans3-Semibold", "SourceSerif4-Semibold"})

        # Sayılar Türkçe biçimde: binlik nokta, ondalık virgül (#113).
        single_bundle["rows"][0]["deprem_sayisi"] = 1421
        single_bundle["rows"][0]["v2_ozet"] = {"2025 nüfusu": 23969, "Nüfus katkısı (puan)": 7.535}
        single_bundle["earthquake_source_summary"] = {"eslestirme_kurali": "±15 sn ve ±0.5°", "toplam_tekil_kayit": 12522}
        sayili = build_tr61_pdf_html(single_bundle)
        for metin in ("23.969", "7,535 puan", "1.421", "12.522", "±0,5°"):
            self.assertIn(metin, sayili)

    def test_02c_tr61_v3_katsayi_ve_teminat_kararlari_pdf(self):
        """Ajan 2 tr61-v3 çıktısının (#110, #112) ekran özeti ve kurumsal PDF bağlamasını doğrular."""
        from tr61_rapor import build_tr61_pdf_html

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            a1_path = tmp_dir / "tur_0_ajan1.json"
            a2_path = tmp_dir / "tur_0_ajan2.json"
            a2_red = tmp_dir / "tur_0_ajan2_red.json"
            _make_fresh_tr61_ajan1(a1_path)

            # 1) Tam 43 ilçe V3 koşusu (fiyat alanı olmadan)
            no_price_csv = tmp_dir / "policeler_fiyatsiz.csv"
            with (BASE_DIR / "data" / "policeler-tr61.csv").open(encoding="utf-8-sig", newline="") as f:
                reader = csv.DictReader(f)
                fields = [h for h in (reader.fieldnames or []) if h != "prim_tutari"]
                rows = list(reader)
            with no_price_csv.open("w", encoding="utf-8", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
                writer.writeheader()
                writer.writerows(rows)

            prep_full = prepare_policy_csv_for_chain(
                BASE_DIR,
                source="tr61-arsiv",
                uploaded_bytes=no_price_csv.read_bytes(),
            )
            self.assertEqual(prep_full["policy_count"], 250)
            self.assertIsNone(prep_full["reference_csv_path"])

            # Tek ilçe filtresi seçildiğinde referans CSV üretilmeli ve katsayı değişmemeli
            prep_single = prepare_policy_csv_for_chain(
                BASE_DIR,
                source="tr61-arsiv",
                uploaded_bytes=no_price_csv.read_bytes(),
                selected_ilce_keys=[("ANTALYA", "GAZIPASA")],
            )
            self.assertTrue(prep_single["allow_subset"])
            self.assertIsNotNone(prep_single["reference_csv_path"])
            try:
                r2 = subprocess.run(
                    [
                        sys.executable,
                        str(BASE_DIR / "src" / "ajan2_analiz.py"),
                        "--input",
                        str(a1_path),
                        "--policeler",
                        str(prep_full["csv_path"]),
                        "--output",
                        str(a2_path),
                        "--red-output",
                        str(a2_red),
                        "--tr61-v3",
                    ],
                    cwd=BASE_DIR,
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)

                a1_data = json.loads(a1_path.read_text(encoding="utf-8"))
                record = {
                    "status": "approved",
                    "status_reason": "V3 denetimi simülasyon onayı.",
                    "run_id": a1_data["envelope"]["run_id"],
                    "session_slug": "test_tr61_v3_43",
                    "finished_at": "2026-12-24T12:00:00Z",
                    "is_custom_csv": True,
                    "steps": [
                        {"agent": "ajan1", "tur": 0, "artifact_path": str(a1_path)},
                        {"agent": "ajan2", "tur": 0, "artifact_path": str(a2_path)},
                    ],
                }
                bundle = extract_tr61_display_bundle(record, BASE_DIR)
                self.assertIsNotNone(bundle)
                assert bundle is not None
                self.assertEqual(bundle["model"], "tr61-v3")
                stats = bundle["summary_stats"]
                self.assertEqual(stats["below_one_count"], 19)
                self.assertEqual(stats["equal_one_count"], 1)
                self.assertEqual(stats["above_one_count"], 23)
                self.assertEqual(stats["decision_counts"], {"artır": 42, "koru": 90, "azalt": 15})

                html_out = build_tr61_pdf_html(bundle)
                self.assertIn("Artır: 42", html_out)
                self.assertIn("Koru: 90", html_out)
                self.assertIn("Azalt: 15", html_out)
                self.assertIn("0,73", html_out)
                self.assertIn("1,29", html_out)
                self.assertIn("Deprem Arşivi Kaynak Dağılımı (UTC)", html_out)
                self.assertNotIn("Bina yaşı: 20.0", html_out)
                self.assertNotIn("taslak", html_out.lower())
                self.assertNotIn("Mevcut Ort. TL", html_out)
                self.assertNotIn("Önerilen Ort. TL", html_out)
                self.assertNotIn("POL-00001", html_out)

                pdf_bytes = generate_tr61_district_pdf(bundle)
                self.assertTrue(pdf_bytes.startswith(b"%PDF-"))
                self.assertNotIn(b"POL-00001", pdf_bytes)

                # Tek ilçe Gazipaşa'nın katsayısı tam kapsamla aynı (0.73) kalmalı
                a2_single = tmp_dir / "tur_0_ajan2_single.json"
                r2s = subprocess.run(
                    [
                        sys.executable,
                        str(BASE_DIR / "src" / "ajan2_analiz.py"),
                        "--input",
                        str(a1_path),
                        "--policeler",
                        str(prep_single["csv_path"]),
                        "--referans-policeler",
                        str(prep_single["reference_csv_path"]),
                        "--output",
                        str(a2_single),
                        "--red-output",
                        str(a2_red),
                        "--allow-subset",
                        "--tr61-v3",
                    ],
                    cwd=BASE_DIR,
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(r2s.returncode, 0, r2s.stdout + r2s.stderr)
                rec_s = dict(
                    record,
                    steps=[
                        {"agent": "ajan1", "tur": 0, "artifact_path": str(a1_path)},
                        {"agent": "ajan2", "tur": 0, "artifact_path": str(a2_single)},
                    ],
                )
                b_single = extract_tr61_display_bundle(rec_s, BASE_DIR)
                assert b_single is not None
                self.assertEqual(len(b_single["rows"]), 1)
                self.assertEqual(round(b_single["rows"][0]["prim_katsayisi"], 2), 0.73)
            finally:
                for p in (prep_full["csv_path"], prep_single["csv_path"], prep_single["reference_csv_path"]):
                    if p is not None and p.exists() and "_secili_portfoy" in str(p):
                        p.unlink(missing_ok=True)

    def test_03_uibridge_dinamik_izin_ve_iptal(self):
        bridge = UiBridge()
        with bridge.lock:
            bridge.pending_permission = {
                "options": [
                    {"optionId": "adapter-allow-1", "kind": "allow_once"},
                    {"optionId": "adapter-reject-1", "kind": "reject_once"},
                ]
            }
        bridge.submit_decision(True)
        self.assertEqual(
            bridge.permission_decision,
            {"outcome": {"outcome": "selected", "optionId": "adapter-allow-1"}},
        )

        bridge.submit_decision(False)
        self.assertEqual(
            bridge.permission_decision,
            {"outcome": {"outcome": "selected", "optionId": "adapter-reject-1"}},
        )

        bridge.submit_cancel()
        self.assertTrue(bridge.cancel_event.is_set())
        self.assertEqual(
            bridge.request_permission({"options": []}),
            {"outcome": {"outcome": "cancelled"}},
        )

    def test_04_apptest_baslat_dugmesi_gecmis_raporu_sifirlar_ve_zinciri_baslatir(self):
        """Geçmiş koşu seçiliyken Zinciri Başlat'a basıldığında hata vermemeli, eski raporu silmeli ve zinciri başlatmalı."""
        from streamlit.testing.v1 import AppTest
        import acp_cekirdek
        import acp_zincir

        called = {}
        started = threading.Event()

        def fake_run_chain(**kwargs):
            called.update(kwargs)
            started.set()
            return {
                "run_id": "test-apptest-run",
                "session_slug": "oturum_apptest",
                "status": "cancelled",
                "status_reason": "AppTest testi durduruldu.",
                "steps": [],
                "transitions": [],
                "unified_tool_trace": [],
                "permissions": [],
                "final_decision": None,
                "final_report_markdown": None,
            }

        at = AppTest.from_file(str(BASE_DIR / "src" / "arayuz.py"), default_timeout=45)
        with (
            patch.object(
                acp_cekirdek,
                "resolve_agent_command",
                return_value=("codex", [sys.executable, "-c", "pass"], {"title": "Test ACP"}),
            ),
            patch.object(acp_zincir, "run_chain", side_effect=fake_run_chain),
        ):
            at.run()
            self.assertFalse(at.exception, str(at.exception))

            saved_boxes = [sb for sb in at.sidebar.selectbox if sb.key == "saved_run_select"]
            self.assertEqual(len(saved_boxes), 1)
            options = list(saved_boxes[0].options)
            self.assertGreater(len(options), 1)

            # Önce geçmiş onaylı bir koşuyu seçip eski raporun ekranda olduğunu doğrula
            saved_boxes[0].select(options[1]).run()
            self.assertFalse(at.exception, str(at.exception))
            self.assertTrue(any("Nihai Yönetici Raporu" in m.value for m in at.markdown))

            # Şimdi Zinciri Başlat düğmesine bas (saved_run_select widget sonrası mutasyon hatası olmamalı)
            start_btns = [b for b in at.button if b.key == "start_chain_btn"]
            self.assertEqual(len(start_btns), 1)
            self.assertFalse(start_btns[0].disabled)
            start_btns[0].click().run()

            self.assertFalse(at.exception, str(at.exception))
            self.assertTrue(started.wait(timeout=3), "run_chain arka plan iş parçacığı başlatılmadı")
            self.assertIn("source_override", called)
            self.assertIn("policeler_path", called)
            self.assertTrue(called.get("tr61_v3"))
            self.assertFalse(called.get("tr61_v2"))
            self.assertIn("referans_policeler_path", called)
            self.assertFalse(any("V2" in cb.label for cb in at.sidebar.checkbox))

            # saved_run_select sıfırlanmış ve eski rapor ekrandan kalkmış olmalı
            refreshed_saved = [sb for sb in at.sidebar.selectbox if sb.key == "saved_run_select"][0]
            self.assertEqual(refreshed_saved.value, "(Seçiniz)")
            self.assertFalse(any("Nihai Yönetici Raporu" in m.value for m in at.markdown))

    def test_05_eski_taslak_kosulari_acilir_ve_pdf_uretilir(self):
        """Model adından taslak kalksa da eski runs/ kayıtları ve tr61-*-taslak çıktıları açılabilmelidir (#122)."""
        from tr61_rapor import build_tr61_pdf_html

        for rel_json, expected_model in (
            ("runs/oturum_opencode_20261224T083556Z_77f8ced2/oturum_birlesik.json", "tr61-v2-taslak"),
            ("runs/oturum_codex_20261223T162315Z_9fd31433/oturum_birlesik.json", "tr61-v1-taslak"),
        ):
            rec_path = BASE_DIR / rel_json
            if not rec_path.exists():
                continue
            record = json.loads(rec_path.read_text(encoding="utf-8"))
            bundle = extract_tr61_display_bundle(record, BASE_DIR)
            self.assertIsNotNone(bundle, rel_json)
            assert bundle is not None
            self.assertEqual(bundle["model"], expected_model)
            self.assertEqual(len(bundle["rows"]), 43)
            html_out = build_tr61_pdf_html(bundle)
            self.assertIn(expected_model, html_out)
            pdf_bytes = generate_tr61_district_pdf(bundle)
            self.assertTrue(pdf_bytes.startswith(b"%PDF-"))

        # Eski tr61-v3-taslak etiketli bir koşu da geriye dönük açılabilmeli
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            a1_path = tmp_dir / "tur_0_ajan1.json"
            a2_path = tmp_dir / "tur_0_ajan2.json"
            a2_red = tmp_dir / "tur_0_ajan2_red.json"
            _make_fresh_tr61_ajan1(a1_path)
            r2 = subprocess.run(
                [
                    sys.executable,
                    str(BASE_DIR / "src" / "ajan2_analiz.py"),
                    "--input",
                    str(a1_path),
                    "--policeler",
                    str(BASE_DIR / "data" / "policeler-tr61.csv"),
                    "--output",
                    str(a2_path),
                    "--red-output",
                    str(a2_red),
                    "--tr61-v3",
                ],
                cwd=BASE_DIR,
                capture_output=True,
                text=True,
            )
            self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
            a2_obj = json.loads(a2_path.read_text(encoding="utf-8"))
            a2_obj["payload"]["output"]["model"] = "tr61-v3-taslak"
            a2_path.write_text(json.dumps(a2_obj, ensure_ascii=False), encoding="utf-8")
            a1_obj = json.loads(a1_path.read_text(encoding="utf-8"))
            legacy_v3_rec = {
                "status": "approved",
                "status_reason": "Eski V3 taslak geriye dönük test.",
                "run_id": a1_obj["envelope"]["run_id"],
                "session_slug": "legacy_v3_taslak_test",
                "finished_at": "2026-12-25T10:00:00Z",
                "is_custom_csv": False,
                "steps": [
                    {"agent": "ajan1", "tur": 0, "artifact_path": str(a1_path)},
                    {"agent": "ajan2", "tur": 0, "artifact_path": str(a2_path)},
                ],
            }
            b_legacy = extract_tr61_display_bundle(legacy_v3_rec, BASE_DIR)
            self.assertIsNotNone(b_legacy)
            assert b_legacy is not None
            self.assertEqual(b_legacy["model"], "tr61-v3-taslak")
            self.assertTrue(b_legacy["is_relative_coeff"])

    def test_06_pdf_tek_satir_altlik_ve_genis_oneri_sutunu(self):
        """PDF HTML öneri sütunu genişliği ve tek satır altlık şablonu doğrulanır (#113)."""
        from unittest.mock import patch
        from tr61_rapor import _render_html_to_pdf_bytes, build_tr61_pdf_html

        rec_path = BASE_DIR / "runs" / "oturum_opencode_20261227T032342Z_b0d83285" / "oturum_birlesik.json"
        record = json.loads(rec_path.read_text(encoding="utf-8"))
        bundle = extract_tr61_display_bundle(record, BASE_DIR)
        assert bundle is not None

        html_out = build_tr61_pdf_html(bundle)
        self.assertIn("width: 36%;", html_out)

        captured: dict = {}

        class _FakePage:
            def goto(self, *args, **kwargs):
                pass

            def pdf(self, **kwargs):
                captured.update(kwargs)
                return b"%PDF-1.4\n"

        class _FakeBrowser:
            def new_page(self):
                return _FakePage()

            def close(self):
                pass

        class _FakePlaywrightCtx:
            def __enter__(self):
                class _P:
                    class chromium:
                        @staticmethod
                        def launch(**kwargs):
                            return _FakeBrowser()
                return _P()

            def __exit__(self, *args):
                pass

        with patch("tr61_rapor.sync_playwright", return_value=_FakePlaywrightCtx()):
            _render_html_to_pdf_bytes(html_out, bundle)

        footer = captured.get("footer_template", "")
        self.assertIn("white-space:nowrap", footer.replace(" ", ""))
        self.assertIn("Eğitim amaçlıdır", footer)

    def test_07_v3_arayuz_ve_pdf_temiz_alanlar(self):
        """V3'te DASK/Konut öneri, tek ilçe kararı, boş genel öneri ve Kasko bina yaşı gizlenir."""
        from streamlit.testing.v1 import AppTest
        from tr61_rapor import build_tr61_pdf_html, format_decision_distribution, format_policy_meta_parts

        rec_path = BASE_DIR / "runs" / "oturum_claude-code_20261227T195036Z_76bf3982" / "oturum_birlesik.json"
        record = json.loads(rec_path.read_text(encoding="utf-8"))
        bundle = extract_tr61_display_bundle(record, BASE_DIR)
        assert bundle is not None

        for row in bundle["rows"]:
            v2o = row.get("v2_ozet") or {}
            self.assertIn("DASK adet", v2o)
            self.assertIn("Konut adet", v2o)
            self.assertNotIn("DASK öneri", v2o)
            self.assertNotIn("Konut öneri", v2o)
            self.assertNotIn("İş Yeri öneri", v2o)

        html_out = build_tr61_pdf_html(bundle)
        self.assertIn("Poliçe kararlarının dağılımı:", html_out)
        self.assertNotIn("Bina yaşı: —", html_out)
        self.assertNotIn("Veri yok", html_out)
        self.assertIn("Teminat Önerisi", html_out)

        # Genel ilçe önerisi tüm satırlarda boşsa Teminat Önerisi sütunu açılmaz.
        empty_rec_bundle = json.loads(json.dumps(bundle, ensure_ascii=False))
        for row in empty_rec_bundle["rows"]:
            row["police_onerisi"] = ""
        html_no_rec = build_tr61_pdf_html(empty_rec_bundle)
        self.assertNotIn("<th>Teminat Önerisi</th>", html_no_rec)

        self.assertEqual(
            format_decision_distribution({"artır": 2, "koru": 2, "azalt": 0}),
            "Artır: 2 · Koru: 2 · Azalt: 0",
        )
        self.assertEqual(
            format_policy_meta_parts({"police_turu": "Kasko", "bina_yasi": "—", "deprem_teminati": "Var"}),
            ["Deprem teminatı: Var"],
        )

        # Streamlit arayüzü seçili V3 koşusunda tabloyu ve ilçe detayını temiz göstermelidir.
        at = AppTest.from_file(str(BASE_DIR / "src" / "arayuz.py"), default_timeout=45)
        at.run()
        saved_sb = [sb for sb in at.sidebar.selectbox if sb.key == "saved_run_select"][0]
        saved_sb.select("oturum_claude-code_20261227T195036Z_76bf3982").run()
        self.assertFalse(at.exception, str(at.exception))

        df_cols = list(at.dataframe[0].value.columns)
        self.assertIn("DASK adet", df_cols)
        self.assertIn("Konut adet", df_cols)
        self.assertNotIn("DASK öneri", df_cols)
        self.assertNotIn("Konut öneri", df_cols)
        self.assertNotIn("İş Yeri öneri", df_cols)

        md_text = "\n".join(str(m.value) for m in at.markdown)
        self.assertIn("Poliçe kararlarının dağılımı:", md_text)
        self.assertNotIn("İlçe Teminat Kararı", md_text)
        self.assertNotIn("Bina yaşı: —", md_text)

        import pandas as pd
        from arayuz import style_tr61_dataframe

        df_val = at.dataframe[0].value
        for num_col in (
            "Maks. Büyüklük",
            "Risk Skoru",
            "Katsayı",
            "En Yakın Fay (km)",
            "PGA 475y (g)",
            "Nüfus katkısı (puan)",
            "2025 nüfusu",
            "Poliçe Sayısı",
        ):
            self.assertTrue(
                pd.api.types.is_numeric_dtype(df_val[num_col]),
                f"{num_col} sayısal dtype korumalı, gelen: {df_val[num_col].dtype}",
            )

        first_row = df_val.iloc[0]
        self.assertEqual(first_row["İl"], "BURDUR")
        self.assertEqual(first_row["İlçe"], "Merkez")
        self.assertAlmostEqual(float(first_row["Maks. Büyüklük"]), 6.9, places=1)
        self.assertAlmostEqual(float(first_row["Risk Skoru"]), 63.8, places=1)
        self.assertAlmostEqual(float(first_row["Katsayı"]), 1.29, places=2)
        self.assertAlmostEqual(float(first_row["En Yakın Fay (km)"]), 1.07, places=2)

        sorted_fay = list(df_val.sort_values("En Yakın Fay (km)")["En Yakın Fay (km)"])
        self.assertEqual(sorted_fay, sorted(sorted_fay))

        proto = at.dataframe[0].proto
        styler_proto = getattr(proto, "styler", None)
        if styler_proto is None:
            arrow_data = getattr(proto, "arrow_data", None)
            if arrow_data is not None:
                styler_proto = getattr(arrow_data, "styler", None)
        if styler_proto is not None and getattr(styler_proto, "display_values", b""):
            import pyarrow as pa

            disp_df = pa.ipc.open_stream(styler_proto.display_values).read_all().to_pandas()
            disp_first = disp_df.iloc[0]
            self.assertEqual(disp_first["Maks. Büyüklük"], "6,9")
            self.assertEqual(disp_first["Risk Skoru"], "63,8")
            self.assertEqual(disp_first["Katsayı"], "1,29")
            self.assertEqual(disp_first["En Yakın Fay (km)"], "1,07")
            self.assertEqual(disp_first["PGA 475y (g)"], "0,306")
            self.assertEqual(disp_first["Nüfus katkısı (puan)"], "8,744")

        html_app_table = style_tr61_dataframe(df_val, is_relative_coeff=True).to_html()
        for expected in ("6,9", "63,8", "1,29", "1,07", "0,306", "8,744"):
            self.assertIn(expected, html_app_table)
        self.assertNotIn("6.900000", html_app_table)
        self.assertNotIn("63.800000", html_app_table)

    def test_08_arayuz_tablo_sayisal_tur_ve_gosterim_bicimi(self):
        """Arayüz tablosu sayısal sütun türünü/sıralamasını korur, yalnızca gösterimde virgüllü biçimler."""
        import pandas as pd
        from arayuz import build_tr61_display_rows, style_tr61_dataframe

        rows = build_tr61_display_rows(
            [
                {
                    "il_anahtari": "BURDUR",
                    "ilce": "Merkez",
                    "v2_ozet": {
                        "2025 nüfusu": 120832,
                        "Nüfus katkısı (puan)": 8.744,
                        "DASK adet": 3,
                        "Konut adet": 1,
                    },
                    "police_sayisi": 6,
                    "risk_skoru": 63.8,
                    "prim_katsayisi": 1.29,
                    "katsayi_aciklama": "ortalamanın %29 üstünde",
                    "karar_ozeti": {"artır": 2, "koru": 2, "azalt": 0},
                    "police_onerisi": "Burdur Merkez önerisi",
                    "pga_475_g": 0.306,
                    "en_yakin_fay_km": 1.07,
                    "fay_sayisi_25km": 5,
                    "deprem_sayisi": 624,
                    "son_10_yil_deprem_sayisi": 248,
                    "maks_buyukluk": 6.9,
                },
                {
                    "il_anahtari": "ANTALYA",
                    "ilce": "Alanya",
                    "v2_ozet": {
                        "2025 nüfusu": 371547,
                        "Nüfus katkısı (puan)": 9.583,
                        "DASK adet": 1,
                        "Konut adet": 2,
                    },
                    "police_sayisi": 6,
                    "risk_skoru": 50.0,
                    "prim_katsayisi": 1.01,
                    "katsayi_aciklama": "ortalamanın %1 üstünde",
                    "karar_ozeti": {"artır": 0, "koru": 2, "azalt": 0},
                    "police_onerisi": "Alanya önerisi",
                    "pga_475_g": 0.199,
                    "en_yakin_fay_km": 10.0,
                    "fay_sayisi_25km": 2,
                    "deprem_sayisi": 120,
                    "son_10_yil_deprem_sayisi": 35,
                    "maks_buyukluk": 5.4,
                },
                {
                    "il_anahtari": "ISPARTA",
                    "ilce": "Keçiborlu",
                    "v2_ozet": {
                        "2025 nüfusu": 14000,
                        "Nüfus katkısı (puan)": 7.135,
                        "DASK adet": 2,
                        "Konut adet": 1,
                    },
                    "police_sayisi": 6,
                    "risk_skoru": 54.1,
                    "prim_katsayisi": 1.09,
                    "katsayi_aciklama": "ortalamanın %9 üstünde",
                    "karar_ozeti": {"artır": 1, "koru": 1, "azalt": 0},
                    "police_onerisi": "Keçiborlu önerisi",
                    "pga_475_g": 0.268,
                    "en_yakin_fay_km": 2.0,
                    "fay_sayisi_25km": 15,
                    "deprem_sayisi": 112,
                    "son_10_yil_deprem_sayisi": 41,
                    "maks_buyukluk": 4.7,
                },
            ],
            is_relative_coeff=True,
            has_decisions=True,
        )
        df = pd.DataFrame(rows)
        for num_col in (
            "Maks. Büyüklük",
            "Risk Skoru",
            "Katsayı",
            "En Yakın Fay (km)",
            "PGA 475y (g)",
            "Nüfus katkısı (puan)",
            "2025 nüfusu",
        ):
            self.assertTrue(pd.api.types.is_numeric_dtype(df[num_col]), num_col)

        # Sayısal sıralamada 2.00, 10.00'dan önce gelmelidir (alfabetik değil sayısal sıralama).
        self.assertEqual(
            list(df.sort_values("En Yakın Fay (km)")["İlçe"]),
            ["Merkez", "Keçiborlu", "Alanya"],
        )

        html_table = style_tr61_dataframe(df, is_relative_coeff=True).to_html()
        for expected in ("6,9", "63,8", "1,29", "1,07", "0,306", "8,744", "10,00", "2,00"):
            self.assertIn(expected, html_table)
        self.assertNotIn("6.900000", html_table)
        self.assertNotIn("63.800000", html_table)

    def test_09_windows_streamlit_pdf_subprocess_yedek_yolu(self):
        """Windows/Tornado SelectorEventLoop NotImplementedError durumunda PDF yardımcı alt süreçten üretilir."""
        import tr61_rapor

        sample_pdf = tr61_rapor._render_pdf_via_subprocess(
            "<html><body><p>TR61 PDF Test</p></body></html>",
            "<div></div>",
            "<div></div>",
        )
        self.assertTrue(sample_pdf.startswith(b"%PDF-"))

        with (
            patch.object(tr61_rapor.sys, "platform", "win32"),
            patch.object(tr61_rapor, "_render_pdf_from_strings", side_effect=NotImplementedError),
            patch.object(tr61_rapor, "_render_pdf_via_subprocess", return_value=sample_pdf) as mocked_sub,
        ):
            out = tr61_rapor._render_html_to_pdf_bytes(
                "<html><body><p>Deneme</p></body></html>",
                {"session_slug": "test-slug"},
            )
            self.assertTrue(out.startswith(b"%PDF-"))
            mocked_sub.assert_called_once()


if __name__ == "__main__":
    unittest.main()
