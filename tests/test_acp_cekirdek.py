"""
EMİN SİGORTA (Grup D) — Çekirdek ve Arayüz (Zed ACP) Birim Testleri.

Kapsam:
- `config.json` yükleme, çoklu ACP aracı seçimi ve `.env`/API anahtarı yasağı
- Zed ACP `initialize -> session/new -> session/prompt` tam protokol el sıkışması
- `session/request_permission` onay ve red kararlarının çift katmanlı `outcome` biçimiyle iletilmesi
- `fs/read_text_file` çalışma dizini sınır güvenliği (path traversal engelleme)
- `SessionLogger` ile JSON ve JSONL oturum kayıtlarının zaman damgalı üretilmesi
- `docs/mesaj-bicimi.md` V1-V7 zarf doğrulamasının `data/ornek-ajan1.json` üzerinde çalışması
"""

import json
import os
import queue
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

from acp_cekirdek import (  # noqa: E402
    ChainCancelledError,
    SessionLogger,
    ZedAcpClient,
    build_acp_subprocess_env,
    load_config,
    prepare_terminal_command,
    redact_log_value,
    resolve_agent_command,
    select_permission_decision,
    validate_agent_message,
    validate_rejection_envelope,
    verify_no_repo_secrets,
)


class TestAcpCekirdek(unittest.TestCase):
    def test_tc00_otelere_makine_yolu_yazilmaz(self):
        """Kayıtlar repo yolunu göreli yapar ve harici Windows yollarını ayıklar."""
        repo_root = Path("C:/Users/student/work repo/group-d")
        sample = {
            "repo_file": "C:/Users/student/work repo/group-d/runs/output.json",
            "tool_file": r"C:\Users\student\AppData\Local\Programs\agent.exe",
            "sandbox_file": r"C:\Users\student\AppData\Local\Packages\app\AC\#!sandbox.{abc-123}\Temp\output.json",
            "file_link": "/C:/Users/student/work%20repo/group-d/runs/output.json",
        }
        saved = json.dumps(redact_log_value(sample, repo_root), ensure_ascii=False)
        self.assertNotIn("Users", saved)
        self.assertNotIn("student", saved)
        self.assertNotIn("work repo", saved)
        self.assertNotIn("abc-123", saved)
        self.assertNotIn("Temp", saved)
        self.assertIn("<local-path>", saved)
        with tempfile.TemporaryDirectory() as tmp:
            logger = SessionLogger(Path(tmp), "path-test", [sample["tool_file"]], repo_root)
            logger.log_event("path_check", sample)
            log_path = logger.finalize("end_turn", sample["tool_file"])
            persisted = log_path.read_text(encoding="utf-8") + logger.jsonl_path.read_text(encoding="utf-8")
            self.assertNotIn("Users", persisted)
            self.assertNotIn("student", persisted)

    def test_web_adresleri_korunur_yerel_yollar_gizlenir(self):
        root = Path("C:/Users/student/group-d")
        for text in (
                "[TÜİK](https://veriportali.tuik.gov.tr/tr/databrowser) · Tutarlar TL",
                "http://www.koeri.boun.edu.tr/sismo/a.asp", "HTTPS://ornek.org/a",
                "https://ornek.org/home/rapor", "[Rapor](https://ornek.org/tr/home/rapor?yil=2025) · TL",
                "https://ornek.org:8443/Users/rapor.html"):
            with self.subTest(text=text):
                self.assertEqual(redact_log_value(text, root), text)
        for text in (
                r"D:\gizli\a.txt", "D:/gizli/a.txt", "/D:/gizli/a.txt", "file:///D:/gizli/a.txt",
                r"satir\nD:\gizli\a.txt", "/home/gizli/a", "/Users/gizli/a",
                "https://ornek.org/a D:/gizli/a.txt", "https://ornek.org/D:/gizli/a.txt",
                "https://ornek.org/a?dosya=file:///D:/gizli/a.txt", "s:/gizli/a", "p://gizli/a",
                "https://ornek.org/home/rapor /home/gizli/a", "https://ornek.org/a?dosya=/home/gizli/a",
                "https://ornek.org/home/rapor,/Users/gizli/a", "https://ornek.org:/home/gizli/a",
                r"https://ornek.org/a\n/home/gizli/a", "https://ornek.org/home/D:/gizli/a"):
            with self.subTest(text=text):
                saved = redact_log_value(text, root)
                self.assertNotIn("gizli", saved)
                self.assertIn("<local-path>", saved)

    def test_tc01_config_ve_coklu_arac_secimi(self):
        """config.json geçerli olmalı ve ayar üzerinden araç değiştirilebilmeli."""
        config = load_config(BASE_DIR / "config.json")
        self.assertIn(config["active_agent"], config["agents"])

        fake_which = lambda name: f"/usr/bin/{name}"
        for agent_name in ["claude-code", "mistral-vibe", "codex", "gemini", "opencode"]:
            key, cmd, _ = resolve_agent_command(config, agent_override=agent_name, which_fn=fake_which)
            self.assertEqual(key, agent_name)
            self.assertTrue(len(cmd) >= 1)
        _, gemini_cmd, _ = resolve_agent_command(config, "gemini", which_fn=fake_which)
        self.assertEqual(gemini_cmd, ["/usr/bin/gemini", "--acp"])
        _, opencode_cmd, _ = resolve_agent_command(config, "opencode", which_fn=fake_which)
        self.assertEqual(opencode_cmd, ["/usr/bin/opencode", "acp"])
        for config_name in ("config.json", "config.example.json"):
            packaged = load_config(BASE_DIR / config_name)
            self.assertEqual(packaged["agents"]["gemini"]["preferred_binaries"], [])
            self.assertEqual(packaged["agents"]["opencode"]["preferred_binaries"], [])

    def test_tc01b_ajan_cozumu_venv_yolunda_arar(self):
        """Kurulu ACP çalıştırıcısı sistem PATH'inde olmasa da repo .venv içinden bulunmalı."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bin_dir = root / ".venv" / ("Scripts" if os.name == "nt" else "bin")
            bin_dir.mkdir(parents=True)
            binary = "fixture-acp"
            executable = bin_dir / (binary + ".cmd" if os.name == "nt" else binary)
            executable.write_text("@echo off\r\n" if os.name == "nt" else "#!/bin/sh\nexit 0\n", encoding="utf-8")
            if os.name != "nt":
                executable.chmod(0o755)

            config = load_config(BASE_DIR / "config.json")
            config["agents"]["codex"]["preferred_binaries"] = [binary]
            _, command, _ = resolve_agent_command(config, "codex", repo_root=root)

            self.assertEqual(Path(command[0]).resolve(), executable.resolve())

    def test_tc02_gizli_anahtar_ve_env_yasagi(self):
        """Repoda .env dosyası veya config içinde API anahtarı varsa hata fırlatmalı."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            with self.assertRaises(RuntimeError):
                verify_no_repo_secrets(tmp_path, {"api_key": "sk-test-12345"})

            (tmp_path / ".env").write_text("ANTHROPIC_API_KEY=sk-123", encoding="utf-8")
            with self.assertRaises(RuntimeError):
                verify_no_repo_secrets(tmp_path, {"active_agent": "claude-code", "agents": {}})

    def test_tc03_acp_tam_oturum_izin_onayi_ve_loglama(self):
        """initialize -> session/new -> session/prompt + permission onay + fs okuma + log kaydı."""
        mock_agent = BASE_DIR / "tests" / "mock_acp_agent.py"
        with tempfile.TemporaryDirectory() as tmp:
            logs_dir = Path(tmp) / "logs"
            cmd = [sys.executable, str(mock_agent)]
            logger = SessionLogger(logs_dir=logs_dir, agent_key="test-acp", command=cmd, cwd=BASE_DIR)

            def approve_once(params):
                options = params.get("options", [])
                self.assertTrue(any(o["optionId"] == "allow_once" for o in options))
                return {"outcome": {"outcome": "selected", "optionId": "allow_once"}}

            streamed = []
            client = ZedAcpClient(
                command=cmd,
                cwd=BASE_DIR,
                logger=logger,
                permission_handler=approve_once,
                stream_printer=streamed.append,
                timeout_sec=15,
            )
            result = client.run_session("config.json dosyasını kontrol et")

            self.assertEqual(result["session_id"], "sess-test-001")
            self.assertEqual(result["stop_reason"], "end_turn")
            self.assertIn("config.json okundu", result["assistant_output"])

            log_path = Path(result["log_path"])
            self.assertTrue(log_path.exists())
            self.assertTrue(logger.jsonl_path.exists())

            saved = json.loads(log_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["status"], "end_turn")
            self.assertEqual(len(saved["permissions"]), 1)
            self.assertEqual(saved["permissions"][0]["decision"]["outcome"]["optionId"], "allow_once")
            self.assertTrue(any(tc["tool"] == "fs/read_text_file" for tc in saved["tool_calls"]))

    def test_tc04_acp_izin_reddi_yonetimi(self):
        """Kullanıcı izni reddettiğinde ajan bunu almalı ve dosya okunmamalı."""
        mock_agent = BASE_DIR / "tests" / "mock_acp_agent.py"
        with tempfile.TemporaryDirectory() as tmp:
            logs_dir = Path(tmp) / "logs"
            cmd = [sys.executable, str(mock_agent)]
            logger = SessionLogger(logs_dir=logs_dir, agent_key="test-acp", command=cmd, cwd=BASE_DIR)

            client = ZedAcpClient(
                command=cmd,
                cwd=BASE_DIR,
                logger=logger,
                permission_handler=lambda _: {"outcome": {"outcome": "selected", "optionId": "reject_once"}},
                stream_printer=lambda _: None,
                timeout_sec=15,
            )
            result = client.run_session("config.json dosyasını kontrol et")
            self.assertIn("reddedildi", result["assistant_output"])
            saved = json.loads(Path(result["log_path"]).read_text(encoding="utf-8"))
            self.assertFalse(any(tc["tool"] == "fs/read_text_file" for tc in saved["tool_calls"]))

    def test_tc05_path_traversal_guvenligi(self):
        """Çalışma dizini dışındaki dosya okuma girişimi engellenmeli."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            logger = SessionLogger(logs_dir=tmp_path / "logs", agent_key="sec", command=["echo"], cwd=BASE_DIR)
            client = ZedAcpClient(command=["echo"], cwd=BASE_DIR, logger=logger)
            with self.assertRaises(PermissionError):
                client._safe_workspace_path("../../Windows/System32/drivers/etc/hosts")

    def test_tc06_ortak_mesaj_bicimi_dogrulama(self):
        """data/ornek-ajan1.json dosyası docs/mesaj-bicimi.md V1-V7 ve içerik kurallarından geçmeli."""
        ornek1 = json.loads((BASE_DIR / "data" / "ornek-ajan1.json").read_text(encoding="utf-8"))
        self.assertEqual(validate_agent_message(ornek1, expected_seq=1), [])

        bozuk = {"envelope": {"msg_id": "gecersiz"}, "payload": {}}
        errors = validate_agent_message(bozuk)
        self.assertGreaterEqual(len(errors), 4)

    def test_tc07_ornek_ajan2_ve_red_zarfi_dogrulama(self):
        """data/ornek-ajan2.json ve Onay/Red Zarfı doğrulamaları çalışmalı."""
        ornek2 = json.loads((BASE_DIR / "data" / "ornek-ajan2.json").read_text(encoding="utf-8"))
        self.assertEqual(validate_agent_message(ornek2, expected_seq=2), [])

        red_ok = {
            "durum": "red",
            "hedef_ajan": "ajan1",
            "gerekce": "kayitlar[0].uretim_zamani 14 günden eski",
            "sorunlu_alanlar": ["kayitlar[0].uretim_zamani"],
        }
        self.assertEqual(validate_rejection_envelope(red_ok), [])

        onay_ok = {
            "durum": "onay",
            "hedef_ajan": None,
            "gerekce": "Tüm alanlar geçerli.",
            "sorunlu_alanlar": [],
        }
        self.assertEqual(validate_rejection_envelope(onay_ok), [])

        red_eksik = {"durum": "red", "hedef_ajan": None, "gerekce": "", "sorunlu_alanlar": []}
        self.assertGreaterEqual(len(validate_rejection_envelope(red_eksik)), 3)

    def test_tc08_fs_read_line_limit(self):
        """fs/read_text_file line ve limit parametreleriyle kısmi okuma yapabilmeli."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            sample = tmp_path / "sample.txt"
            sample.write_text("satir1\nsatir2\nsatir3\nsatir4\n", encoding="utf-8")
            logger = SessionLogger(logs_dir=tmp_path / "logs", agent_key="fs", command=["echo"], cwd=tmp_path)
            sent = []
            client = ZedAcpClient(command=["echo"], cwd=tmp_path, logger=logger)
            client._send_result = lambda req_id, result: sent.append((req_id, result))
            client._handle_server_request({
                "id": 7,
                "method": "fs/read_text_file",
                "params": {"path": "sample.txt", "line": 2, "limit": 2},
            })
            self.assertEqual(sent[0][0], 7)
            self.assertEqual(sent[0][1]["content"], "satir2\nsatir3\n")

    def test_tc09_subprocess_env_api_anahtarlarini_temizler(self):
        """Sağlayıcı API anahtarları ACP alt sürecine aktarılmamalı (#91)."""
        base = {
            "PATH": "/usr/bin",
            "OPENAI_API_KEY": "sk-openai-secret",
            "CODEX_API_KEY": "codex-secret",
            "ANTHROPIC_API_KEY": "sk-ant-secret",
            "ANTHROPIC_AUTH_TOKEN": "tok-ant",
            "MISTRAL_API_KEY": "mis-secret",
            "GEMINI_API_KEY": "gem-secret",
            "GOOGLE_API_KEY": "goog-secret",
            "CUSTOM_LLM_API_KEY": "custom-secret",
            "SAFE_VAR": "ok",
        }
        cleaned = build_acp_subprocess_env(BASE_DIR, base_env=base, is_windows=False)
        for forbidden in (
            "OPENAI_API_KEY",
            "CODEX_API_KEY",
            "ANTHROPIC_API_KEY",
            "ANTHROPIC_AUTH_TOKEN",
            "MISTRAL_API_KEY",
            "GEMINI_API_KEY",
            "GOOGLE_API_KEY",
            "CUSTOM_LLM_API_KEY",
        ):
            self.assertNotIn(forbidden, cleaned)
        self.assertEqual(cleaned["SAFE_VAR"], "ok")
        self.assertEqual(cleaned["PYTHONUTF8"], "1")

    def test_tc10_dinamik_izin_option_id_secimi(self):
        """Adaptörden gelen options[].kind alanına göre gerçek optionId seçilmeli (#90)."""
        opts = [
            {"optionId": "custom-allow-step", "name": "İzin ver", "kind": "allow_once"},
            {"optionId": "custom-deny-step", "name": "Reddet", "kind": "reject_once"},
        ]
        self.assertEqual(
            select_permission_decision(opts, True),
            {"outcome": {"outcome": "selected", "optionId": "custom-allow-step"}},
        )
        self.assertEqual(
            select_permission_decision(opts, False),
            {"outcome": {"outcome": "selected", "optionId": "custom-deny-step"}},
        )
        only_allow = [{"optionId": "always-ok", "kind": "allow_always"}]
        self.assertEqual(
            select_permission_decision(only_allow, True),
            {"outcome": {"outcome": "selected", "optionId": "always-ok"}},
        )
        self.assertEqual(
            select_permission_decision(only_allow, False),
            {"outcome": {"outcome": "cancelled"}},
        )

    def test_tc11_terminal_create_guvenlik_ve_shell_izni(self):
        """terminal/create basit komutta shell=False seçmeli ve izinsiz komutu engellemeli (#91)."""
        cmd, uses_shell = prepare_terminal_command("python --version")
        self.assertFalse(uses_shell)
        self.assertEqual(cmd, ["python", "--version"])

        shell_cmd, needs_shell = prepare_terminal_command("echo merhaba && echo tamam")
        self.assertTrue(needs_shell)
        self.assertIn("&&", shell_cmd)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            logger = SessionLogger(logs_dir=tmp_path / "logs", agent_key="term", command=["echo"], cwd=tmp_path)
            sent_errors = []
            client = ZedAcpClient(
                command=["echo"],
                cwd=tmp_path,
                logger=logger,
                permission_handler=lambda _: {"outcome": {"outcome": "selected", "optionId": "reject_once"}},
                require_terminal_permission=True,
            )
            client._send_error = lambda req_id, code, message: sent_errors.append((req_id, code, message))
            client._handle_server_request({
                "id": 99,
                "method": "terminal/create",
                "params": {"command": "echo test && echo blocked"},
            })
            self.assertEqual(len(sent_errors), 1)
            self.assertIn("reddedildi", sent_errors[0][2])

    def test_tc12_etkinlik_bazli_timeout_ve_canli_arac_bildirimi(self):
        """Ara bildirim geldikçe bekleme süresi sıfırlanmalı ve tool_callback canlı tetiklenmeli."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            logger = SessionLogger(logs_dir=tmp_path / "logs", agent_key="codex", command=["echo"], cwd=tmp_path)
            live_tools = []
            client = ZedAcpClient(
                command=["echo"],
                cwd=tmp_path,
                logger=logger,
                tool_callback=live_tools.append,
                timeout_sec=1,
            )
            client._send_json = lambda obj: None
            client._msg_queue.put((
                "msg",
                {
                    "jsonrpc": "2.0",
                    "method": "session/update",
                    "params": {
                        "update": {
                            "sessionUpdate": "tool_call",
                            "toolCallId": "tc-live-1",
                            "title": "python src/ajan1_toplayici.py",
                            "status": "completed",
                        }
                    },
                },
            ))
            client._msg_queue.put(("msg", {"jsonrpc": "2.0", "id": 1, "result": {"stopReason": "end_turn"}}))

            # t=100.0 başlangıç -> t=100.8 araç bildirimi idle süresini 101.8'e uzatır -> t=101.5 başarılı biter
            with mock.patch("acp_cekirdek.time.monotonic", side_effect=[100.0, 100.0, 100.8, 101.5]):
                res = client.call("session/prompt", {"sessionId": "s1"})

            self.assertEqual(res["stopReason"], "end_turn")
            self.assertEqual(len(live_tools), 1)
            self.assertEqual(live_tools[0]["toolCallId"], "tc-live-1")

            # fs/read_text_file gibi istemci aracı istekleri de canlı tool_callback tetiklemeli
            (tmp_path / "ornek.txt").write_text("merhaba", encoding="utf-8")
            client._handle_server_request({
                "id": 77,
                "method": "fs/read_text_file",
                "params": {"path": "ornek.txt"},
            })
            self.assertEqual(len(live_tools), 2)
            self.assertEqual(live_tools[1]["tool"], "fs/read_text_file")

            # Etkinlik yoksa idle_sec (1 sn) sonunda TimeoutError üretmeli
            client2 = ZedAcpClient(command=["echo"], cwd=tmp_path, logger=logger, timeout_sec=1)
            client2._send_json = lambda obj: None
            with mock.patch.object(client2._msg_queue, "get", side_effect=queue.Empty):
                with mock.patch("acp_cekirdek.time.monotonic", side_effect=[200.0, 200.0, 201.1]):
                    with self.assertRaises(TimeoutError) as ctx:
                        client2.call("session/prompt", {"sessionId": "s2"})
            self.assertIn("etkinlik olmadan", str(ctx.exception))

    def test_tc13_terminal_beklerken_iptal_ve_toplam_sure_siniri(self):
        """terminal/wait_for_exit beklerken iptal isteğini ve toplam süre sınırını hemen uygulamalı."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            logger = SessionLogger(logs_dir=tmp_path / "logs", agent_key="codex", command=["echo"], cwd=tmp_path)

            # 1) İptal testi: uzun süren terminal işleminde cancel_event erken durdurmalı
            cancel_evt = threading.Event()
            sent_results = []
            client = ZedAcpClient(
                command=["echo"],
                cwd=tmp_path,
                logger=logger,
                require_terminal_permission=False,
                timeout_sec=300,
                cancel_event=cancel_evt,
            )
            client._send_json = lambda obj: sent_results.append(obj)
            client._handle_server_request({
                "id": 10,
                "method": "terminal/create",
                "params": {"command": sys.executable, "args": ["-c", "import time; time.sleep(30)"]},
            })
            term_id = sent_results[-1]["result"]["terminalId"]
            proc = client._terminals[term_id]["proc"]

            timer = threading.Timer(0.15, cancel_evt.set)
            timer.start()
            started = time.monotonic()
            try:
                with self.assertRaises(ChainCancelledError):
                    client._handle_server_request({
                        "id": 11,
                        "method": "terminal/wait_for_exit",
                        "params": {"terminalId": term_id},
                    })
            finally:
                timer.cancel()
                client.close()
            self.assertLess(time.monotonic() - started, 3.0)
            self.assertIsNotNone(proc.poll())

            # 2) Toplam süre sınırı: timeout_sec=300 olsa da max_deadline aşılmamalı
            client_dl = ZedAcpClient(
                command=["echo"],
                cwd=tmp_path,
                logger=logger,
                require_terminal_permission=False,
                timeout_sec=300,
            )
            dl_results = []
            client_dl._send_json = lambda obj: dl_results.append(obj)
            client_dl._handle_server_request({
                "id": 20,
                "method": "terminal/create",
                "params": {"command": sys.executable, "args": ["-c", "import time; time.sleep(30)"]},
            })
            term_id_dl = dl_results[-1]["result"]["terminalId"]
            proc_dl = client_dl._terminals[term_id_dl]["proc"]
            started_dl = time.monotonic()
            try:
                with self.assertRaises(TimeoutError):
                    client_dl._handle_server_request(
                        {
                            "id": 21,
                            "method": "terminal/wait_for_exit",
                            "params": {"terminalId": term_id_dl},
                        },
                        max_deadline=started_dl + 0.25,
                    )
            finally:
                client_dl.close()
            self.assertLess(time.monotonic() - started_dl, 3.0)
            self.assertIsNotNone(proc_dl.poll())


if __name__ == "__main__":
    unittest.main(verbosity=2)
