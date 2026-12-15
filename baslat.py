#!/usr/bin/env python3
"""
EMİN SİGORTA (Grup D) — Çapraz-OS Tek Komutlu Başlatıcı (Windows · macOS · Linux).

Yalnızca Python standart kütüphanesi ile çalışır:
1. İlk çalışmada repo kökünde izole `.venv` sanal ortamı oluşturur (sistem Python'una dokunmaz).
2. `requirements.txt` bağımlılıklarını ve Playwright Chromium tarayıcısını kurar.
3. `config.json` eksikse `config.example.json` şablonundan oluşturur.
4. Sonraki çalıştırmalarda kurulumu atlayıp doğrudan Streamlit web arayüzünü açar.
5. `--sadece-kur` (veya `--setup-only`) ile arayüzü açmadan yalnız kurulum ve doğrulama yapar.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import venv
from pathlib import Path
from typing import Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parent
VENV_DIR = REPO_ROOT / ".venv"
REQUIREMENTS_FILE = REPO_ROOT / "requirements.txt"
CONFIG_FILE = REPO_ROOT / "config.json"
CONFIG_EXAMPLE_FILE = REPO_ROOT / "config.example.json"
MARKER_FILENAME = ".kurulum_tamam.json"


def safe_print(*values: object, sep: str = " ", end: str = "\n", flush: bool = True) -> None:
    """Windows konsol kod sayfalarında Türkçe karakter/ok simgesi kaynaklı çökmesini önler."""
    text = sep.join(str(v) for v in values) + end
    encoding = getattr(sys.stdout, "encoding", None)
    if encoding:
        text = text.encode(encoding, errors="backslashreplace").decode(encoding)
    sys.stdout.write(text)
    if flush:
        sys.stdout.flush()


def get_venv_bin_dir(venv_dir: Path = VENV_DIR, is_windows: Optional[bool] = None) -> Path:
    """İşletim sistemine uygun `.venv` çalıştırılabilir klasörünü döner."""
    win = (os.name == "nt") if is_windows is None else is_windows
    return venv_dir / ("Scripts" if win else "bin")


def get_venv_python(venv_dir: Path = VENV_DIR, is_windows: Optional[bool] = None) -> Path:
    """İşletim sistemine uygun `.venv` Python yorumlayıcısının yolunu döner."""
    win = (os.name == "nt") if is_windows is None else is_windows
    bin_dir = get_venv_bin_dir(venv_dir, is_windows=win)
    return bin_dir / ("python.exe" if win else "python")


def build_venv_env(venv_dir: Path = VENV_DIR, base_env: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    """`.venv` bin/Scripts klasörünü PATH başına ekler ve `PYTHONUTF8=1` ayarlar."""
    env = dict(os.environ if base_env is None else base_env)
    bin_dir = get_venv_bin_dir(venv_dir)
    bin_str = str(bin_dir)

    path_key = next((k for k in env if k.upper() == "PATH"), "PATH")
    current_path = env.get(path_key, "")
    parts = [p for p in current_path.split(os.pathsep) if p]
    if bin_str not in parts:
        env[path_key] = os.pathsep.join([bin_str] + parts) if parts else bin_str

    env["VIRTUAL_ENV"] = str(venv_dir)
    env["PYTHONUTF8"] = "1"
    env.setdefault("PYTHONIOENCODING", "utf-8")
    return env


def compute_requirements_hash(requirements_path: Path = REQUIREMENTS_FILE) -> str:
    """`requirements.txt` içeriğinin SHA-256 özetini döner."""
    if not requirements_path.exists():
        raise FileNotFoundError(f"Bağımlılık dosyası bulunamadı: {requirements_path}")
    return hashlib.sha256(requirements_path.read_bytes()).hexdigest()


def ensure_config_file(repo_root: Path = REPO_ROOT) -> Path:
    """`config.json` yoksa `config.example.json` şablonundan kopyalar."""
    cfg = repo_root / "config.json"
    example = repo_root / "config.example.json"
    if not cfg.exists():
        if not example.exists():
            raise FileNotFoundError("Ne config.json ne de config.example.json bulunamadı.")
        shutil.copyfile(example, cfg)
        safe_print("[+] config.json, config.example.json şablonundan oluşturuldu.")
    return cfg


def is_setup_current(venv_dir: Path = VENV_DIR, requirements_path: Path = REQUIREMENTS_FILE) -> bool:
    """`.venv` ve kurulum işaretçisinin güncel `requirements.txt` ile eşleşip eşleşmediğini kontrol eder."""
    venv_python = get_venv_python(venv_dir)
    marker_path = venv_dir / MARKER_FILENAME
    if not venv_python.exists() or not marker_path.exists():
        return False
    try:
        marker = json.loads(marker_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    expected_hash = compute_requirements_hash(requirements_path)
    return marker.get("requirements_sha256") == expected_hash


def _run_checked(cmd: List[str], cwd: Path, env: Dict[str, str], step_label: str) -> None:
    safe_print(f"[*] {step_label}...")
    result = subprocess.run(cmd, cwd=str(cwd), env=env)
    if result.returncode != 0:
        raise RuntimeError(f"Adım başarısız oldu ({step_label}), çıkış kodu: {result.returncode}")


def ensure_environment(
    repo_root: Path = REPO_ROOT,
    force_reinstall: bool = False,
    skip_playwright: bool = False,
) -> Path:
    """İzole `.venv` ortamını, Python bağımlılıklarını ve Playwright Chromium'u kurar/doğrular."""
    venv_dir = repo_root / ".venv"
    req_path = repo_root / "requirements.txt"
    ensure_config_file(repo_root)

    if not force_reinstall and is_setup_current(venv_dir, req_path):
        safe_print("[+] Mevcut .venv ortamı güncel; kurulum atlanıyor.")
        return get_venv_python(venv_dir)

    venv_python = get_venv_python(venv_dir)
    if not venv_python.exists():
        safe_print(f"[*] İzole sanal ortam oluşturuluyor: {venv_dir}")
        venv.create(str(venv_dir), with_pip=True)

    env = build_venv_env(venv_dir)
    _run_checked(
        [
            str(venv_python),
            "-m",
            "pip",
            "install",
            "--upgrade",
            "--disable-pip-version-check",
            "--progress-bar",
            "off",
            "--retries",
            "8",
            "--timeout",
            "60",
            "pip",
        ],
        cwd=repo_root,
        env=env,
        step_label="pip güncelleniyor",
    )
    _run_checked(
        [
            str(venv_python),
            "-m",
            "pip",
            "install",
            "--disable-pip-version-check",
            "--progress-bar",
            "off",
            "--prefer-binary",
            "--only-binary=matplotlib,numpy,pandas",
            "--retries",
            "8",
            "--timeout",
            "60",
            "-r",
            str(req_path),
        ],
        cwd=repo_root,
        env=env,
        step_label="Python bağımlılıkları kuruluyor (requirements.txt)",
    )

    if not skip_playwright:
        _run_checked(
            [str(venv_python), "-m", "playwright", "install", "chromium"],
            cwd=repo_root,
            env=env,
            step_label="Playwright Chromium tarayıcısı kuruluyor",
        )

    marker_path = venv_dir / MARKER_FILENAME
    marker_payload = {
        "requirements_sha256": compute_requirements_hash(req_path),
        "python": platform.python_version(),
        "platform": platform.system(),
        "playwright_skipped": skip_playwright,
    }
    marker_path.write_text(json.dumps(marker_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    safe_print("[+] Kurulum tamamlandı ve işaretlendi.")
    return venv_python


def verify_environment(venv_python: Path, repo_root: Path = REPO_ROOT) -> None:
    """Çekirdek ayarlarını, gizli anahtar yasağını ve temel paket importlarını doğrular."""
    env = build_venv_env(repo_root / ".venv")
    _run_checked(
        [
            str(venv_python),
            "-c",
            "import pandas, numpy, matplotlib, requests, playwright, streamlit, certifi; print('Paketler OK')",
        ],
        cwd=repo_root,
        env=env,
        step_label="Kurulu Python paketleri doğrulanıyor",
    )
    _run_checked(
        [str(venv_python), str(repo_root / "src" / "acp_cekirdek.py"), "--check"],
        cwd=repo_root,
        env=env,
        step_label="Çekirdek yapılandırma ve gizli anahtar denetimi",
    )


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="EMİN SİGORTA (Grup D) — Tek Komutlu Çapraz-OS Başlatıcı"
    )
    parser.add_argument(
        "--sadece-kur",
        "--setup-only",
        dest="setup_only",
        action="store_true",
        help="Arayüzü açmadan yalnız .venv kurulumunu ve ortam doğrulamasını yapar.",
    )
    parser.add_argument(
        "--yeniden-kur",
        "--reinstall",
        dest="reinstall",
        action="store_true",
        help="Bağımlılık kurulumunu baştan çalıştırır.",
    )
    parser.add_argument(
        "--playwright-atla",
        dest="skip_playwright",
        action="store_true",
        help="Playwright tarayıcı kurulumunu atlar (yalnızca özel durumlar için).",
    )
    parser.add_argument(
        "--cli",
        action="store_true",
        help="Streamlit web arayüzü yerine doğrudan 3 ajanlı CLI zincirini (src/acp_zincir.py) başlatır.",
    )
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    safe_print("=== EMİN SİGORTA (Grup D) — Çapraz-OS Başlatıcı ===")
    try:
        venv_python = ensure_environment(
            repo_root=REPO_ROOT,
            force_reinstall=args.reinstall,
            skip_playwright=args.skip_playwright,
        )
        verify_environment(venv_python, repo_root=REPO_ROOT)
    except Exception as exc:
        safe_print(f"[HATA] Kurulum/doğrulama başarısız: {exc}")
        return 1

    if args.setup_only:
        safe_print("[+] --sadece-kur tamamlandı. Program çalıştırılmaya hazır.")
        return 0

    env = build_venv_env(REPO_ROOT / ".venv")
    if args.cli:
        cmd = [str(venv_python), str(REPO_ROOT / "src" / "acp_zincir.py")]
        safe_print("[*] 3 ajanlı CLI zinciri başlatılıyor...")
    else:
        cmd = [str(venv_python), "-m", "streamlit", "run", str(REPO_ROOT / "src" / "arayuz.py")]
        safe_print("[*] Streamlit web arayüzü başlatılıyor...")

    try:
        return subprocess.run(cmd, cwd=str(REPO_ROOT), env=env).returncode
    except KeyboardInterrupt:
        safe_print("\n[*] Kullanıcı tarafından durduruldu.")
        return 0


if __name__ == "__main__":
    sys.exit(main())
