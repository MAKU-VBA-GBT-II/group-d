"""
EMİN SİGORTA (Grup D) — Çapraz-OS Başlatıcı (`baslat.py`) ve Paketleme Birim Testleri.

Duyuru 14 (İnşa Haftası 3) gereksinimlerini doğrular:
- `config.json` ve `config.example.json` dosyalarının UTF-8 BOM'suz olması ve 3 resmî demo ACP aracını içermesi
- `.gitignore` içinde `.venv/` ve `.env` bulunması
- `baslat.py` izole `.venv` yolları, `--sadece-kur` / `--setup-only` bayrakları ve `config.example.json` yedeği
- `acp_cekirdek.build_acp_subprocess_env` ile `.venv/bin` / `.venv\\Scripts` PATH başı ve `PYTHONUTF8=1` aktarımı
- `redact_log_value` ile Windows, macOS (`/Users/...`) ve Linux (`/home/...`) yerel yollarının maskelenmesi
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
for p in (str(REPO_ROOT), str(SRC_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import baslat  # noqa: E402
from acp_cekirdek import build_acp_subprocess_env, redact_log_value  # noqa: E402


class TestCaprazOsPaketleme(unittest.TestCase):
    def test_config_dosyalari_bomsuz_ve_3_demo_aracini_icerir(self):
        for name in ("config.json", "config.example.json"):
            path = REPO_ROOT / name
            self.assertTrue(path.exists(), f"{name} eksik")
            raw = path.read_bytes()
            self.assertFalse(raw.startswith(b"\xef\xbb\xbf"), f"{name} UTF-8 BOM içermemeli")
            data = json.loads(raw.decode("utf-8"))
            agents = data["agents"]

            self.assertEqual(agents["mistral-vibe"]["command"], ["vibe-acp"])
            self.assertEqual(
                agents["claude-code"]["command"],
                ["npx", "-y", "@agentclientprotocol/claude-agent-acp"],
            )
            self.assertEqual(
                agents["codex"]["command"],
                ["npx", "-y", "@agentclientprotocol/codex-acp"],
            )

    def test_gitignore_venv_ve_env_icerir(self):
        lines = {
            line.strip()
            for line in (REPO_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.strip().startswith("#")
        }
        self.assertIn(".venv/", lines)
        self.assertIn(".env", lines)

    def test_requirements_txt_temel_paketleri_icerir(self):
        req_text = (REPO_ROOT / "requirements.txt").read_text(encoding="utf-8").lower()
        for pkg in ("pandas", "numpy", "matplotlib", "requests", "playwright", "streamlit", "certifi"):
            self.assertIn(pkg, req_text)

    def test_requirements_python313_wheel_sinirlarini_korur(self):
        req_text = (REPO_ROOT / "requirements.txt").read_text(encoding="utf-8").lower()
        for spec in (
            "pandas>=2.3.3,<3.0",
            "numpy>=2.3.4,<3.0",
            "matplotlib>=3.10.7,<3.11",
            "streamlit>=1.68.0,<2.0",
        ):
            self.assertIn(spec, req_text)

        workflow = (REPO_ROOT / ".github" / "workflows" / "capraz-os-test.yml").read_text(encoding="utf-8")
        self.assertIn('python-version: ["3.11", "3.13"]', workflow)

    def test_baslat_bayraklari_ve_config_yedegi(self):
        args1 = baslat.parse_args(["--sadece-kur"])
        self.assertTrue(args1.setup_only)
        args2 = baslat.parse_args(["--setup-only"])
        self.assertTrue(args2.setup_only)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            sample = {"active_agent": "codex", "agents": {}}
            (tmp_root / "config.example.json").write_text(json.dumps(sample), encoding="utf-8")
            created = baslat.ensure_config_file(tmp_root)
            self.assertTrue(created.exists())
            self.assertEqual(json.loads(created.read_text(encoding="utf-8")), sample)

    def test_baslat_venv_isaretci_hash_kontrolu(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            req = tmp_root / "requirements.txt"
            req.write_text("pandas>=2.0.0\n", encoding="utf-8")
            venv_dir = tmp_root / ".venv"
            py_path = baslat.get_venv_python(venv_dir)
            py_path.parent.mkdir(parents=True, exist_ok=True)
            py_path.write_text("", encoding="utf-8")

            self.assertFalse(baslat.is_setup_current(venv_dir, req))

            marker = venv_dir / baslat.MARKER_FILENAME
            marker.write_text(
                json.dumps({"requirements_sha256": baslat.compute_requirements_hash(req)}),
                encoding="utf-8",
            )
            self.assertTrue(baslat.is_setup_current(venv_dir, req))

            # requirements.txt değişince yeniden kurulum tetiklenmeli
            req.write_text("pandas>=2.0.0\ncertifi>=2024.0.0\n", encoding="utf-8")
            self.assertFalse(baslat.is_setup_current(venv_dir, req))

    def test_acp_subprocess_env_windows_ve_posix(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            win_scripts = tmp_root / ".venv" / "Scripts"
            posix_bin = tmp_root / ".venv" / "bin"
            win_scripts.mkdir(parents=True)
            posix_bin.mkdir(parents=True)

            win_env = build_acp_subprocess_env(tmp_root, base_env={"Path": r"C:\Windows\System32"}, is_windows=True)
            self.assertEqual(win_env["PYTHONUTF8"], "1")
            self.assertTrue(win_env["Path"].startswith(str(win_scripts.resolve())))

            posix_env = build_acp_subprocess_env(tmp_root, base_env={"PATH": "/usr/bin:/bin"}, is_windows=False)
            self.assertEqual(posix_env["PYTHONUTF8"], "1")
            self.assertTrue(posix_env["PATH"].startswith(str(posix_bin.resolve())))

    def test_redact_log_value_macos_ve_linux_yollari(self):
        sample = {
            "mac": "/Users/ogrenci/Desktop/group-d/runs/a.json",
            "linux": "/home/runner/work/group-d/runs/a.json",
            "url": "file:///Users/ogrenci/.cache/tool.js:10:2",
        }
        redacted = redact_log_value(sample)
        dumped = json.dumps(redacted, ensure_ascii=False)
        self.assertNotIn("ogrenci", dumped)
        self.assertNotIn("runner", dumped)
        self.assertIn("<local-path>", dumped)


if __name__ == "__main__":
    unittest.main()
