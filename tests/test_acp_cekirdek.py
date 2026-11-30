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
import sys
import tempfile
import unittest
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = BASE_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from acp_cekirdek import (  # noqa: E402
    SessionLogger,
    ZedAcpClient,
    load_config,
    resolve_agent_command,
    validate_agent_message,
    verify_no_repo_secrets,
)


class TestAcpCekirdek(unittest.TestCase):
    def test_tc01_config_ve_coklu_arac_secimi(self):
        """config.json geçerli olmalı ve ayar üzerinden araç değiştirilebilmeli."""
        config = load_config(BASE_DIR / "config.json")
        self.assertIn(config["active_agent"], config["agents"])

        fake_which = lambda name: f"/usr/bin/{name}"
        for agent_name in ["claude-code", "mistral-vibe", "codex", "gemini", "opencode"]:
            key, cmd, _ = resolve_agent_command(config, agent_override=agent_name, which_fn=fake_which)
            self.assertEqual(key, agent_name)
            self.assertTrue(len(cmd) >= 1)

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
        """data/ornek-ajan1.json dosyası docs/mesaj-bicimi.md V1-V7 kurallarından geçmeli."""
        ornek1 = json.loads((BASE_DIR / "data" / "ornek-ajan1.json").read_text(encoding="utf-8"))
        self.assertEqual(validate_agent_message(ornek1, expected_seq=1), [])

        bozuk = {"envelope": {"msg_id": "gecersiz"}, "payload": {}}
        errors = validate_agent_message(bozuk)
        self.assertGreaterEqual(len(errors), 4)


if __name__ == "__main__":
    unittest.main(verbosity=2)
