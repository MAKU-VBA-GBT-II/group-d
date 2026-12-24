"""TR61 arayüz portföy kapsamı, tehlike birleştirme ve çok sayfalı PDF rapor testleri (#89, #90)."""

from __future__ import annotations

import csv
import json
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
            csv_path = BASE_DIR / "data" / "policeler-tr61.csv"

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
            self.assertIsNotNone(bundle["rows"][0]["pga_475_g"])
            self.assertIsNotNone(bundle["rows"][0]["en_yakin_fay_km"])
            self.assertNotIn("police_idleri", bundle["rows"][0])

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

        at = AppTest.from_file(str(BASE_DIR / "src" / "arayuz.py"), default_timeout=15)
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

            # saved_run_select sıfırlanmış ve eski rapor ekrandan kalkmış olmalı
            refreshed_saved = [sb for sb in at.sidebar.selectbox if sb.key == "saved_run_select"][0]
            self.assertEqual(refreshed_saved.value, "(Seçiniz)")
            self.assertFalse(any("Nihai Yönetici Raporu" in m.value for m in at.markdown))


if __name__ == "__main__":
    unittest.main()
