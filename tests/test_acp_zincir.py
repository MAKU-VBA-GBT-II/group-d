"""
EMİN SİGORTA (Grup D) — Çekirdek ve Arayüz: 3 Ajanlı Zincir ve Geri Gönderme Testleri.

Kapsam:
- Uçtan uca başarılı zincir (`Ajan 1 -> Ajan 2 -> Ajan 3 -> onay`)
- Geri gönderme döngüsü (`bozuk girdi -> Ajan 2 red -> Ajan 1 yenileme -> Ajan 2 -> Ajan 3 onay`)
- Üst sınır (max_red_turu=0/1/2) aşıldığında çökmeden kontrollü duruş (`max_retry_reached`)
- Kullanıcı izin reddi (`rejected_by_user`)
- Birleşik oturum kaydı (`runs/<oturum>/oturum_birlesik.json` ve `logs/birlesik_*.json`)
"""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

BASE_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = BASE_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from acp_zincir import (  # noqa: E402
    _build_ajan1_prompt,
    _build_ajan2_prompt,
    _build_ajan3_prompt,
    run_chain,
)


class TestAcpZincir(unittest.TestCase):
    def _write_test_config(self, tmp_dir: Path, max_red_turu: int = 2) -> Path:
        cfg = {
            "active_agent": "mock-chain",
            "agents": {
                "mock-chain": {
                    "title": "Mock Chain ACP",
                    "command": [sys.executable, str(BASE_DIR / "tests" / "mock_acp_chain_agent.py")],
                }
            },
            "session": {
                "cwd": str(BASE_DIR),
                "logs_dir": str(tmp_dir / "logs"),
                "runs_dir": str(tmp_dir / "runs"),
                "timeout_sec": 30,
            },
            "chain": {
                "max_red_turu": max_red_turu,
                "default_source": "afad",
                "max_records": 20,
            },
        }
        cfg_path = tmp_dir / "config.json"
        cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        return cfg_path

    def test_tr61_istenen_model_zincirde_korunur(self):
        """Ajan 3 için geçerli V1 bile V2 isteğini karşılamaz."""
        import csv
        from datetime import datetime, timedelta
        from src import ajan2_analiz
        from src.ajan3_denetim import denetle

        archive = BASE_DIR / "data/ajan1/tr61/tr61-deprem-arsivi-task-result.json"
        portfolio = BASE_DIR / "tests/fixtures/policeler-tr61-v2-legacy.csv"
        raw = json.loads(archive.read_text(encoding="utf-8"))
        with portfolio.open(encoding="utf-8-sig", newline="") as f:
            policies = list(csv.DictReader(f))
        fetched = raw["payload"]["source_ref"]["fetched_at"]
        now = datetime.fromisoformat(fetched.replace("Z", "+00:00")).replace(microsecond=0) + timedelta(days=1)

        def session(prompt, session_mode=None):
            # ACP taşımasını taklit et, gerçek hesap ve denetim kodlarını çalıştır.
            args = prompt.split("`python src/", 1)[1].split("`", 1)[0].split()
            if args[0] == "ajan2_analiz.py":
                out = BASE_DIR / args[args.index("--output") + 1]
                with mock.patch.object(ajan2_analiz, "datetime", wraps=datetime) as clock:
                    clock.now.return_value = now
                    self.assertTrue(ajan2_analiz.run_analysis(archive, portfolio, out, tr61_v2=returned_v2))
                if drop_rule:
                    msg = json.loads(out.read_text(encoding="utf-8"))
                    del msg["payload"]["output"]["prim_toplama_kurali"]
                    out.write_text(json.dumps(msg), encoding="utf-8")
            else:
                self.assertEqual(args[0], "ajan3_denetim.py")
                src = BASE_DIR / args[args.index("--input") + 1]
                msg = json.loads(src.read_text(encoding="utf-8"))
                decision = denetle(msg, now, raw, policies)
                dest = BASE_DIR / args[args.index("--decision") + 1]
                dest.write_text(json.dumps(decision), encoding="utf-8")
            return {"stop_reason": "end_turn"}

        for requested_v2, returned_v2, drop_rule, error in (
                (False, False, False, None), (True, True, False, None),
                (True, False, False, "payload.output.model"),
                (True, True, True, "payload.output.prim_toplama_kurali")):
            with self.subTest(requested_v2=requested_v2, returned_v2=returned_v2, drop_rule=drop_rule), \
                    tempfile.TemporaryDirectory(dir=BASE_DIR) as tmp, \
                    mock.patch("acp_zincir.ZedAcpClient.run_session", side_effect=session):
                events = []
                result = run_chain(
                    config_path=self._write_test_config(Path(tmp)), source_override="tr61-arsiv",
                    tr61_v2=requested_v2, initial_ajan1_override=archive, max_red_turu_override=0,
                    require_step_permission=False, event_callback=events.append,
                )
                if error is None:
                    self.assertEqual(result["status"], "approved", result["status_reason"])
                else:
                    self.assertEqual(result["status"], "failed")
                    self.assertIn(error, result["status_reason"])
                    self.assertIsNone(result["final_report_path"])
                    self.assertEqual([s["agent"] for s in result["steps"]], ["ajan1", "ajan2"])
                    self.assertTrue(any(e["type"] == "validation" and e["agent"] == "ajan2"
                                        and not e["ok"] for e in events))

    def test_tr61_v2_varsayilani_ayardan_gelir(self):
        """Seçim verilmezse ayar geçerli, açık seçim ayardan üstün, AFAD akışı V2 dışında."""
        for source, configured, requested, expected in (
                ("tr61-arsiv", True, None, True), ("tr61-arsiv", True, False, False),
                ("tr61-arsiv", None, None, False), ("tr61-arsiv", False, True, True),
                ("afad", True, None, False)):
            with self.subTest(source=source, configured=configured, requested=requested), \
                    tempfile.TemporaryDirectory(dir=BASE_DIR) as tmp, \
                    mock.patch("acp_zincir.ZedAcpClient.run_session", side_effect=RuntimeError("dur")):
                path = self._write_test_config(Path(tmp))
                cfg = json.loads(path.read_text(encoding="utf-8"))
                cfg["chain"]["default_source"] = source
                if configured is not None:
                    cfg["chain"]["tr61_v2"] = configured
                path.write_text(json.dumps(cfg), encoding="utf-8")
                with self.assertRaisesRegex(RuntimeError, "dur"):
                    run_chain(config_path=path, tr61_v2=requested, require_step_permission=False)
                record = json.loads(next(Path(tmp).glob("runs/*/oturum_birlesik.json")).read_text(encoding="utf-8"))
                self.assertIs(record["tr61_v2"], expected)

    def test_tr61_v3_zincir_skill_referans_ve_zaman_asimi(self):
        """TR61 V3 zinciri --tr61-v3, --referans-policeler, ajan2-teminat-onerisi skill ve uzun adım süresini bağlar."""
        import acp_zincir
        from datetime import datetime, timedelta
        from src import ajan2_analiz
        from src.acp_zincir import DEFAULT_TR61_TASK, _build_ajan2_prompt

        self.assertNotIn("TL prim", DEFAULT_TR61_TASK)
        retry_prompt = _build_ajan2_prompt(
            "TR61",
            "runs/s1/tur_0_ajan1.json",
            "runs/s1/tur_1_ajan2.json",
            "runs/s1/tur_1_ajan2_red.json",
            incoming_red_rel="runs/s1/tur_0_ajan3_karar.json",
            source="tr61-arsiv",
            policeler_rel="runs/_secili/p.csv",
            allow_subset=True,
            tr61_v3=True,
            referans_policeler_rel="runs/_secili/ref.csv",
        )
        self.assertIn("--tr61-v3 --referans-policeler runs/_secili/ref.csv", retry_prompt)
        self.assertIn("runs/s1/oneri", retry_prompt)
        self.assertIn("yalnızca sorunlu `cumle_N.json`", retry_prompt)

        archive = BASE_DIR / "data/ajan1/tr61/tr61-deprem-arsivi-task-result.json"
        portfolio = BASE_DIR / "data/policeler-tr61.csv"
        raw = json.loads(archive.read_text(encoding="utf-8"))
        fetched = raw["payload"]["source_ref"]["fetched_at"]
        now = datetime.fromisoformat(fetched.replace("Z", "+00:00")).replace(microsecond=0) + timedelta(days=1)

        seen_prompts = []
        seen_total_timeouts = []
        orig_init = acp_zincir.ZedAcpClient.__init__

        def capture_init(self_client, *args, **kwargs):
            seen_total_timeouts.append((kwargs.get("timeout_sec"), kwargs.get("max_total_timeout_sec")))
            return orig_init(self_client, *args, **kwargs)

        def v3_session(prompt, session_mode=None):
            seen_prompts.append(prompt)
            args = prompt.split("`python src/", 1)[1].split("`", 1)[0].split()
            if args[0] == "ajan2_analiz.py":
                out = BASE_DIR / args[args.index("--output") + 1]
                pol = BASE_DIR / args[args.index("--policeler") + 1]
                ref = (BASE_DIR / args[args.index("--referans-policeler") + 1]) if "--referans-policeler" in args else None
                with mock.patch.object(ajan2_analiz, "datetime", wraps=datetime) as clock:
                    clock.now.return_value = now
                    self.assertTrue(
                        ajan2_analiz.run_analysis(
                            archive, pol, out, allow_subset=("--allow-subset" in args), tr61_v3=True, reference_path=ref
                        )
                    )
            else:
                self.assertEqual(args[0], "ajan3_denetim.py")
                dest = BASE_DIR / args[args.index("--decision") + 1]
                rep = BASE_DIR / args[args.index("--report") + 1]
                dest.write_text(
                    json.dumps(
                        {
                            "durum": "onay",
                            "gerekce": "V3 zincir mock onayı.",
                            "sorunlu_alanlar": [],
                            "hedef_ajan": None,
                        },
                        ensure_ascii=False,
                    ),
                    encoding="utf-8",
                )
                rep.write_text("# Rapor\n", encoding="utf-8")
            return {"stop_reason": "end_turn"}

        with (
            tempfile.TemporaryDirectory(dir=BASE_DIR) as tmp,
            mock.patch.object(acp_zincir.ZedAcpClient, "__init__", capture_init),
            mock.patch("acp_zincir.ZedAcpClient.run_session", side_effect=v3_session),
        ):
            cfg_path = self._write_test_config(Path(tmp))
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            cfg["chain"]["default_source"] = "tr61-arsiv"
            cfg["chain"]["tr61_v3"] = True
            cfg_path.write_text(json.dumps(cfg), encoding="utf-8")

            result = run_chain(
                config_path=cfg_path,
                policeler_path=portfolio,
                referans_policeler_path=portfolio,
                initial_ajan1_override=archive,
                max_red_turu_override=0,
                require_step_permission=False,
            )
            self.assertEqual(result["status"], "approved", result["status_reason"])
            self.assertTrue(result["tr61_v3"])
            self.assertFalse(result["tr61_v2"])
            self.assertIn("--referans-policeler", seen_prompts[0])
            self.assertIn("skills/ajan2-teminat-onerisi/SKILL.md", seen_prompts[0])
            self.assertIn("ajan2_oneri.py hazirla", seen_prompts[0])
            self.assertIn("/oneri", seen_prompts[0])
            self.assertIn("--referans-policeler", seen_prompts[1])
            # Ajan 2 tam portföy adımında 11 parça için uzatılmış toplam zaman aşımı (>=2400 sn) tanımlı olmalı
            self.assertGreaterEqual(seen_total_timeouts[0][1] or 0, 2400)

        # V3 çıktısında TL alanı veya V2 modeli gelirse reddedilmeli
        legacy_portfolio = BASE_DIR / "tests/fixtures/policeler-tr61-v2-legacy.csv"

        def bad_v2_model_session(prompt, session_mode=None):
            args = prompt.split("`python src/", 1)[1].split("`", 1)[0].split()
            if args[0] == "ajan2_analiz.py":
                out = BASE_DIR / args[args.index("--output") + 1]
                with mock.patch.object(ajan2_analiz, "datetime", wraps=datetime) as clock:
                    clock.now.return_value = now
                    ajan2_analiz.run_analysis(archive, legacy_portfolio, out, tr61_v2=True)
            return {"stop_reason": "end_turn"}

        with (
            tempfile.TemporaryDirectory(dir=BASE_DIR) as tmp,
            mock.patch("acp_zincir.ZedAcpClient.run_session", side_effect=bad_v2_model_session),
        ):
            cfg_path = self._write_test_config(Path(tmp))
            bad_res = run_chain(
                config_path=cfg_path,
                source_override="tr61-arsiv",
                tr61_v3=True,
                initial_ajan1_override=archive,
                max_red_turu_override=0,
                require_step_permission=False,
            )
            self.assertEqual(bad_res["status"], "failed")
            self.assertIn("tr61-v3-taslak", bad_res["status_reason"])

    def test_01_basarili_uctan_uca_zincir(self):
        """Ajan 1 -> Ajan 2 -> Ajan 3 onay senaryosu birleşik oturum kaydı üretmeli."""
        with tempfile.TemporaryDirectory(dir=BASE_DIR) as tmp:
            tmp_dir = Path(tmp)
            cfg_path = self._write_test_config(tmp_dir, max_red_turu=2)
            cmd = [sys.executable, str(BASE_DIR / "tests" / "mock_acp_chain_agent.py")]
            events = []

            record = run_chain(
                config_path=cfg_path,
                user_task="Deprem verisiyle prim raporu üret",
                permission_handler=lambda _: {"outcome": {"outcome": "selected", "optionId": "allow_once"}},
                event_callback=events.append,
                require_step_permission=True,
                command_override=cmd,
            )

            self.assertEqual(record["status"], "approved")
            self.assertEqual(record["total_red_turu"], 0)
            self.assertEqual([s["agent"] for s in record["steps"]], ["ajan1", "ajan2", "ajan3"])
            self.assertEqual(record["final_decision"]["durum"], "onay")
            self.assertIn("Nihai Yönetici Raporu", record["final_report_markdown"])
            self.assertGreaterEqual(len(record["permissions"]), 6)  # 3 step gate + 3 ACP request_permission
            self.assertGreaterEqual(len(record["unified_tool_trace"]), 3)

            run_json = Path(record["runs_dir"] if "runs_dir" in record else tmp_dir / "runs" / record["session_slug"] / "oturum_birlesik.json")
            self.assertTrue(run_json.exists())

    def test_02_geri_gonderme_dongusu_red_sonrasi_onay(self):
        """Bozuk başlangıç girdisi Ajan 2'den red alır, Ajan 1 yeniden toplar ve Ajan 3 onaylar."""
        with tempfile.TemporaryDirectory(dir=BASE_DIR) as tmp:
            tmp_dir = Path(tmp)
            cfg_path = self._write_test_config(tmp_dir, max_red_turu=2)
            cmd = [sys.executable, str(BASE_DIR / "tests" / "mock_acp_chain_agent.py")]

            record = run_chain(
                config_path=cfg_path,
                user_task="Bozuk başlangıçla red döngüsü testi",
                initial_ajan1_override=BASE_DIR / "tests" / "fixtures" / "ajan1_hatali_girdi.json",
                permission_handler=lambda _: {"outcome": {"outcome": "selected", "optionId": "allow_once"}},
                require_step_permission=False,
                command_override=cmd,
            )

            self.assertEqual(record["status"], "approved")
            self.assertEqual(record["total_red_turu"], 1)
            self.assertEqual([s["agent"] for s in record["steps"]], ["ajan1", "ajan2", "ajan1", "ajan2", "ajan3"])
            self.assertTrue(any(tr["kind"] == "red" and tr["from"] == "ajan2" and tr["to"] == "ajan1" for tr in record["transitions"]))

    def test_ajan3_red_sonrasi_ajan2_tekrar_ve_onay(self):
        with tempfile.TemporaryDirectory(dir=BASE_DIR) as tmp:
            tmp_dir = Path(tmp)
            cfg_path = self._write_test_config(tmp_dir, max_red_turu=2)
            record = run_chain(
                config_path=cfg_path,
                user_task="Ajan 3 red regresyonu",
                permission_handler=lambda _: {"outcome": {"outcome": "selected", "optionId": "allow_once"}},
                require_step_permission=False,
                command_override=[sys.executable, str(BASE_DIR / "tests" / "mock_acp_chain_agent.py")],
            )
            self.assertEqual(record["status"], "approved", record["status_reason"])
            self.assertEqual([s["agent"] for s in record["steps"]], ["ajan1", "ajan2", "ajan3", "ajan2", "ajan3"])
            self.assertEqual(record["total_red_turu"], 1)
            self.assertTrue(any(t["kind"] == "red" and t["from"] == "ajan3" and t["to"] == "ajan2"
                                for t in record["transitions"]))
            karar = json.loads((tmp_dir / "runs" / record["session_slug"] / "tur_0_ajan3_karar.json").read_text())
            self.assertEqual(karar["hedef_ajan"], "ajan2")
            self.assertEqual({p.rsplit(".", 1)[-1] for p in karar["sorunlu_alanlar"]}, {"kaynak", "prim_katsayisi"})

    def test_03_ust_sinir_asildiginda_cokmeden_durur(self):
        """max_red_turu=0 iken red gelirse program çökmeden `max_retry_reached` ile durmalı."""
        with tempfile.TemporaryDirectory(dir=BASE_DIR) as tmp:
            tmp_dir = Path(tmp)
            cfg_path = self._write_test_config(tmp_dir, max_red_turu=0)
            cmd = [sys.executable, str(BASE_DIR / "tests" / "mock_acp_chain_agent.py")]

            record = run_chain(
                config_path=cfg_path,
                user_task="Üst sınır testi",
                initial_ajan1_override=BASE_DIR / "tests" / "fixtures" / "ajan1_hatali_girdi.json",
                permission_handler=lambda _: {"outcome": {"outcome": "selected", "optionId": "allow_once"}},
                require_step_permission=False,
                command_override=cmd,
            )

            self.assertEqual(record["status"], "max_retry_reached")
            self.assertEqual(record["final_decision"]["durum"], "red")

    def test_04_kullanici_izin_reddi_zinciri_durdurur(self):
        """Kullanıcı izin isteğini reddettiğinde zincir `rejected_by_user` ile durmalı."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            cfg_path = self._write_test_config(tmp_dir, max_red_turu=2)
            cmd = [sys.executable, str(BASE_DIR / "tests" / "mock_acp_chain_agent.py")]

            record = run_chain(
                config_path=cfg_path,
                user_task="İzin reddi testi",
                permission_handler=lambda _: {"outcome": {"outcome": "selected", "optionId": "reject_once"}},
                require_step_permission=True,
                command_override=cmd,
            )

            self.assertEqual(record["status"], "rejected_by_user")
            self.assertEqual(len(record["steps"]), 1)

    def test_05_ajan2_promptu_red_zarfini_icerir(self):
        """Ajan 3 Ajan 2'ye red döndüğünde istemde red zarfı yolu yer almalı."""
        prompt = _build_ajan2_prompt(
            user_task="Test",
            in_rel="runs/demo/tur_0_ajan1.json",
            out_rel="runs/demo/tur_1_ajan2.json",
            red_rel="runs/demo/tur_1_ajan2_red.json",
            incoming_red_rel="runs/demo/tur_0_ajan3_karar.json",
        )
        self.assertIn("runs/demo/tur_0_ajan3_karar.json", prompt)
        self.assertIn("sorunlu_alanlar", prompt)


    def test_06_ajan2_prompt_selects_portfolio_by_source(self):
        for source, expected in (
            ("tr61-arsiv", "data/policeler-tr61.csv"),
            ("afad", "data/policeler.csv"),
            ("kandilli", "data/policeler.csv"),
        ):
            with self.subTest(source=source):
                prompt = _build_ajan2_prompt(
                    "Test", "input.json", "output.json", "red.json",
                    incoming_red_rel="previous-red.json", source=source,
                )
                self.assertIn(f"--policeler {expected} --output output.json", prompt)
                self.assertIn("previous-red.json", prompt)

    def test_07_tr61_alt_kapsam_ve_iptal_destegi(self):
        """TR61 alt kapsam CSV'si Ajan 2 ve Ajan 3 istemlerine aynı dosyayı geçirmeli; iptal güvenli durmalı."""
        prompt2 = _build_ajan2_prompt(
            "TR61 testi",
            "runs/demo/a1.json",
            "runs/demo/a2.json",
            "runs/demo/a2_red.json",
            source="tr61-arsiv",
            policeler_rel="runs/_secili_portfoy/test.csv",
            allow_subset=True,
        )
        self.assertIn("--policeler runs/_secili_portfoy/test.csv", prompt2)
        self.assertIn("--allow-subset", prompt2)
        prompt3 = _build_ajan3_prompt(
            "TR61 testi",
            "runs/demo/a2.json",
            "runs/demo/a1.json",
            "runs/demo/a3_karar.json",
            "runs/demo/a3_rapor.md",
            " --policeler runs/_secili_portfoy/test.csv",
        )
        self.assertIn("--policeler runs/_secili_portfoy/test.csv", prompt3)

        with tempfile.TemporaryDirectory(dir=BASE_DIR) as tmp:
            tmp_dir = Path(tmp)
            cfg_path = self._write_test_config(tmp_dir, max_red_turu=2)
            cancel_evt = threading.Event()
            cancel_evt.set()
            record = run_chain(
                config_path=cfg_path,
                user_task="İptal testi",
                command_override=[sys.executable, str(BASE_DIR / "tests" / "mock_acp_chain_agent.py")],
                cancel_event=cancel_evt,
            )
            self.assertEqual(record["status"], "cancelled")
            self.assertIsNone(record["final_report_markdown"])

    def test_08_tr61_prompt_ve_zaman_asiminda_adim_izi_korunur(self):
        """İstemler unittest/dev JSON okumayı yasaklamalı; zaman aşımında kısmi adım izi korunmalı."""
        p1 = _build_ajan1_prompt(
            "TR61", "tr61-arsiv", "runs/x/tur_0_ajan1.json", "r1", 1, 20
        )
        p2 = _build_ajan2_prompt(
            "TR61", "runs/x/tur_0_ajan1.json", "runs/x/tur_0_ajan2.json", "runs/x/tur_0_red.json", source="tr61-arsiv"
        )
        p3 = _build_ajan3_prompt(
            "TR61", "runs/x/tur_0_ajan2.json", "runs/x/tur_0_ajan1.json", "runs/x/k.json", "runs/x/r.md"
        )
        for prompt in (p1, p2, p3):
            self.assertIn("unittest", prompt)
            self.assertIn("satır satır okuma", prompt)

        with tempfile.TemporaryDirectory(dir=BASE_DIR) as tmp:
            tmp_dir = Path(tmp)
            cfg_path = self._write_test_config(tmp_dir, max_red_turu=2)
            events = []
            seen_timeouts = []

            class TimeoutFakeClient:
                def __init__(self, command, cwd, logger, permission_handler=None, stream_printer=None, tool_callback=None, timeout_sec=300, cancel_event=None):
                    self.logger = logger
                    self.tool_callback = tool_callback
                    self._assistant_chunks = ["Kısmi yanıt "]
                    seen_timeouts.append(timeout_sec)

                def run_session(self, prompt_text, session_mode=None):
                    self.logger.record["session_id"] = "sess-timeout-1"
                    tc = {"tool": "tool_call", "toolCallId": "tc-1", "title": "python src/ajan1_toplayici.py", "status": "completed"}
                    self.logger.log_tool_call(tc)
                    if self.tool_callback:
                        self.tool_callback(tc)
                    self.logger.log_permission("Araç izni", [{"optionId": "allow_once"}], {"outcome": {"outcome": "selected", "optionId": "allow_once"}})
                    self.logger.finalize("failed", "Kısmi yanıt", extra={"error": "timeout"})
                    raise TimeoutError("ACP 'session/prompt' isteği 300 sn boyunca etkinlik olmadan yanıtlanmadı.")

            with mock.patch("acp_zincir.ZedAcpClient", TimeoutFakeClient):
                with self.assertRaises(TimeoutError):
                    run_chain(
                        config_path=cfg_path,
                        user_task="TR61 zaman aşımı testi",
                        source_override="tr61-arsiv",
                        permission_handler=lambda _: {"outcome": {"outcome": "selected", "optionId": "allow_once"}},
                        event_callback=events.append,
                    )

            self.assertGreaterEqual(seen_timeouts[0], 300)
            self.assertTrue(any(e.get("type") == "tool_call" for e in events))
            end_ev = [e for e in events if e.get("type") == "chain_end"][-1]
            birlesik = json.loads(Path(end_ev["log_path"]).read_text(encoding="utf-8"))
            self.assertEqual(birlesik["status"], "failed")
            self.assertEqual(len(birlesik["steps"]), 1)
            self.assertEqual(birlesik["steps"][0]["status"], "failed")
            self.assertEqual(len(birlesik["unified_tool_trace"]), 1)
            self.assertEqual(len(birlesik["permissions"]), 2)

    def test_09_uzun_terminal_sirasi_iptal_zinciri_gecikmeden_durdurur(self):
        """Uzun süren terminal/wait_for_exit sırasında İptal'e basıldığında zincir gecikmeden durmalı."""
        with tempfile.TemporaryDirectory(dir=BASE_DIR) as tmp:
            tmp_dir = Path(tmp)
            cfg_path = self._write_test_config(tmp_dir, max_red_turu=0)
            mock_agent = tmp_dir / "mock_slow_terminal_acp.py"
            mock_agent.write_text(
                "\n".join([
                    "import json, sys",
                    "for line in sys.stdin:",
                    "    line = line.strip()",
                    "    if not line:",
                    "        continue",
                    "    msg = json.loads(line)",
                    "    method = msg.get('method')",
                    "    req_id = msg.get('id')",
                    "    if method == 'initialize':",
                    "        sys.stdout.write(json.dumps({'jsonrpc': '2.0', 'id': req_id, 'result': {'protocolVersion': 1}}) + '\\n')",
                    "        sys.stdout.flush()",
                    "    elif method == 'session/new':",
                    "        sys.stdout.write(json.dumps({'jsonrpc': '2.0', 'id': req_id, 'result': {'sessionId': 's-slow'}}) + '\\n')",
                    "        sys.stdout.flush()",
                    "    elif method == 'session/prompt':",
                    "        sys.stdout.write(json.dumps({'jsonrpc': '2.0', 'id': 901, 'method': 'terminal/create', 'params': {'command': sys.executable, 'args': ['-c', 'import time; time.sleep(30)']}}) + '\\n')",
                    "        sys.stdout.flush()",
                    "    elif req_id == 901 and 'result' in msg:",
                    "        term_id = msg['result']['terminalId']",
                    "        sys.stdout.write(json.dumps({'jsonrpc': '2.0', 'id': 902, 'method': 'terminal/wait_for_exit', 'params': {'terminalId': term_id}}) + '\\n')",
                    "        sys.stdout.flush()",
                ]) + "\n",
                encoding="utf-8",
            )
            cancel_evt = threading.Event()
            events = []

            def _on_event(evt):
                events.append(evt)
                if evt.get("type") == "tool_call" and (evt.get("tool_call") or {}).get("tool") == "terminal/create":
                    cancel_evt.set()

            started = time.monotonic()
            record = run_chain(
                config_path=cfg_path,
                user_task="Uzun terminal iptal testi",
                command_override=[sys.executable, str(mock_agent)],
                permission_handler=lambda _: {"outcome": {"outcome": "selected", "optionId": "allow_once"}},
                event_callback=_on_event,
                cancel_event=cancel_evt,
            )
            elapsed = time.monotonic() - started
            self.assertEqual(record["status"], "cancelled")
            self.assertLess(elapsed, 5.0)
            self.assertTrue(any(s.get("status") == "cancelled" for s in record["steps"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
