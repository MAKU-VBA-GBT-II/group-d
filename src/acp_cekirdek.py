#!/usr/bin/env python3
"""
EMİN SİGORTA (Grup D) — Çekirdek ve Arayüz: Zed ACP İstemcisi ve Oturum Kaydedici.

Zed Agent Client Protocol (https://agentclientprotocol.com) standardını kullanarak
`config.json` içinden seçilen ACP uyumlu ajanı alt süreç (stdin/stdout JSON-RPC 2.0)
olarak başlatır; `initialize` -> `session/new` -> `session/prompt` akışını yürütür,
`session/request_permission` izin isteklerini kullanıcıya sorar ve tüm araç/komut
izlerini `logs/` dizinine zaman damgasıyla kaydeder.

Güvenlik Kuralı: Kodda ve ayarlarda hiçbir API anahtarı veya `.env` dosyası bulunmaz;
ajanlar kullanıcının kendi yerel aboneliğiyle çalışır.
"""

from __future__ import annotations

import argparse
import json
import os
import queue
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import quote


class ChainCancelledError(RuntimeError):
    """Kullanıcı ACP oturumunu veya zinciri güvenli biçimde iptal ettiğinde fırlatılır."""


FORBIDDEN_SECRET_KEYS = {
    "api_key",
    "apikey",
    "anthropic_api_key",
    "openai_api_key",
    "gemini_api_key",
    "mistral_api_key",
    "secret",
    "password",
    "token",
}

STRIPPED_PROVIDER_ENV_KEYS = {
    "OPENAI_API_KEY",
    "CODEX_API_KEY",
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_AUTH_TOKEN",
    "CLAUDE_CODE_OAUTH_TOKEN",
    "MISTRAL_API_KEY",
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",
    "GOOGLE_GENERATIVE_AI_API_KEY",
    "OPENROUTER_API_KEY",
    "DEEPSEEK_API_KEY",
    "GROQ_API_KEY",
    "AZURE_OPENAI_API_KEY",
    "COHERE_API_KEY",
    "TOGETHER_API_KEY",
    "XAI_API_KEY",
    "HUGGINGFACE_API_KEY",
    "HF_TOKEN",
}

_SHELL_META_RE = re.compile(r"(?:[|&;><`\n\r]|\$\()")


def is_sensitive_env_var(name: str) -> bool:
    """Sağlayıcı API anahtarı veya gizli belirteç içeren ortam değişkenlerini saptar."""
    upper = str(name).upper()
    if upper in STRIPPED_PROVIDER_ENV_KEYS or str(name).lower() in FORBIDDEN_SECRET_KEYS:
        return True
    return upper.endswith(("_API_KEY", "_AUTH_TOKEN", "_SECRET_KEY"))


def is_permission_allowed(decision: Optional[Dict[str, Any]]) -> bool:
    """Zed ACP RequestPermissionResponse kararının izin verip vermediğini döndürür."""
    if not isinstance(decision, dict):
        return False
    outcome = decision.get("outcome") or {}
    if outcome.get("outcome") != "selected":
        return False
    return str(outcome.get("optionId", "")).startswith("allow")


def select_permission_decision(
    options: Optional[List[Dict[str, Any]]],
    allow: bool,
) -> Dict[str, Any]:
    """
    Adaptörün `options` listesindeki `kind` (ve yedekte `optionId`) alanına göre
    dinamik olarak doğru gerçek `optionId` değerini seçer.
    """
    opts = [opt for opt in (options or []) if isinstance(opt, dict) and opt.get("optionId")]
    if not opts:
        if allow:
            return {"outcome": {"outcome": "selected", "optionId": "allow_once"}}
        return {"outcome": {"outcome": "cancelled"}}

    preferred_kinds = ("allow_once", "allow_always") if allow else ("reject_once", "reject_always")
    prefix = "allow" if allow else "reject"

    for wanted_kind in preferred_kinds:
        for opt in opts:
            if str(opt.get("kind", "")).lower() == wanted_kind:
                return {"outcome": {"outcome": "selected", "optionId": str(opt["optionId"])}}

    for opt in opts:
        if str(opt.get("kind", "")).lower().startswith(prefix):
            return {"outcome": {"outcome": "selected", "optionId": str(opt["optionId"])}}

    for opt in opts:
        if str(opt.get("optionId", "")).lower().startswith(prefix):
            return {"outcome": {"outcome": "selected", "optionId": str(opt["optionId"])}}

    if allow:
        for opt in opts:
            kind_val = str(opt.get("kind", "")).lower()
            if not kind_val.startswith("reject"):
                return {"outcome": {"outcome": "selected", "optionId": str(opt["optionId"])}}

    return {"outcome": {"outcome": "cancelled"}}


def prepare_terminal_command(cmd: Any, args: Optional[List[Any]] = None) -> Tuple[Any, bool]:
    """
    ACP `terminal/create` komutunu doğrular ve gereksiz `shell=True` kullanımını önler.

    Dönüş: `(full_cmd, uses_shell)`
    """
    if not isinstance(cmd, str) or not cmd.strip() or "\x00" in cmd:
        raise ValueError("Geçersiz terminal komutu.")
    if args:
        clean_args = [str(a) for a in args]
        if any("\x00" in a for a in clean_args):
            raise ValueError("Terminal argümanlarında geçersiz karakter.")
        return [cmd] + clean_args, False
    if _SHELL_META_RE.search(cmd):
        return cmd, True
    try:
        parsed = shlex.split(cmd, posix=(os.name != "nt"))
    except ValueError:
        return cmd, True
    if not parsed:
        raise ValueError("Boş terminal komutu.")
    return parsed, False

# http:// ve https:// sonundaki harf sürücü adı değildir. Önünde harf olan yollar
# (ör. JSON içindeki "\\nC:\\Users") yine gizlenir.
_LOCAL_PATH_START = re.compile(
    r"(?i)(?:file:///(?:[A-Z]:[\\/]|Users/|home/)"
    r"|/?(?!(?<=http)s://|(?<=htt)p://)[A-Z]:[\\/]|/(?:Users|home)/)"
)
# Adresin yalnızca sunucu ve yol kısmı. Sorgu (?dosya=/home/...) bilerek dışarıda kalır.
_WEB_URL = re.compile(r"(?i)https?://[\w.-]+(?::\d+)?(?:/[\w.~%+@!$*-]+)*")
_EMAIL_RE = re.compile(r"[\w.%+-]+@[\w.-]+\.[A-Za-z]{2,}")


def build_acp_subprocess_env(
    repo_root: Path,
    base_env: Optional[Dict[str, str]] = None,
    is_windows: Optional[bool] = None,
) -> Dict[str, str]:
    """
    ACP alt süreci için çapraz-OS ortam değişkenlerini hazırlar.

    - Sağlayıcı API anahtarları (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY` vb.)
      alt sürece geçirilmeden önce temizlenir.
    - `.venv/Scripts` (Windows) veya `.venv/bin` (Linux/macOS) klasörü mevcutsa
      `PATH` değişkeninin en başına eklenir ve `PYTHONUTF8=1` zorunlu olarak tanımlanır.
    """
    raw_env = os.environ if base_env is None else base_env
    env = {k: v for k, v in raw_env.items() if not is_sensitive_env_var(k)}
    win = (os.name == "nt") if is_windows is None else is_windows
    sep = ";" if win else ":"

    venv_dir = Path(repo_root).resolve() / ".venv"
    venv_bin = venv_dir / ("Scripts" if win else "bin")

    path_key = next((k for k in env if k.upper() == "PATH"), "PATH")
    current_path = env.get(path_key, "")
    parts = [p for p in current_path.split(sep) if p]

    if venv_bin.is_dir():
        bin_str = str(venv_bin)
        filtered = [p for p in parts if p != bin_str]
        env[path_key] = sep.join([bin_str] + filtered) if filtered else bin_str
        env["VIRTUAL_ENV"] = str(venv_dir)
    if path_key != "PATH":
        env["PATH"] = env.get(path_key, "")

    env["PYTHONUTF8"] = "1"
    env.setdefault("PYTHONIOENCODING", "utf-8")
    return env


def _redact_local_paths(text: str) -> str:
    """Absolute Windows/file URLs are machine-specific; replace each path span."""
    parts: List[str] = []
    cursor = 0
    web_spans = [match.span() for match in _WEB_URL.finditer(text)]
    for match in _LOCAL_PATH_START.finditer(text):
        if match.start() < cursor:
            continue
        # https://site/home/... bir web sayfasıdır, yerel klasör değildir.
        if match.group().lower() in ("/home/", "/users/") and any(
            start < match.start() < end for start, end in web_spans
        ):
            continue
        end = len(text)
        for delimiter in ("'", '"', "`", "<", ">", ")", "]", "\r", "\n"):
            pos = text.find(delimiter, match.end())
            if pos >= 0:
                end = min(end, pos)
        parts.append(text[cursor:match.start()])
        parts.append("<local-path>")
        cursor = end
    parts.append(text[cursor:])
    return "".join(parts)


def redact_log_value(value: Any, repo_root: Optional[Path] = None) -> Any:
    """Recursively remove host paths and email addresses before log persistence."""
    if isinstance(value, str):
        if repo_root is not None:
            root = Path(repo_root).resolve()
            for form in sorted(
                {str(root), root.as_posix(), quote(root.as_posix(), safe="/:")},
                key=len,
                reverse=True,
            ):
                value = value.replace(form, ".")
        value = _redact_local_paths(value)
        return _EMAIL_RE.sub("<redacted-email>", value)
    if isinstance(value, list):
        return [redact_log_value(item, repo_root) for item in value]
    if isinstance(value, dict):
        return {key: redact_log_value(item, repo_root) for key, item in value.items()}
    return value


def safe_print(*values: Any, sep: str = " ", end: str = "\n", flush: bool = False) -> None:
    """Write console text even when the current Windows code page lacks a glyph."""
    text = sep.join(str(value) for value in values) + end
    encoding = getattr(sys.stdout, "encoding", None)
    if encoding:
        text = text.encode(encoding, errors="backslashreplace").decode(encoding)
    sys.stdout.write(text)
    if flush:
        sys.stdout.flush()

UUID4_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$",
    re.IGNORECASE,
)

ISO_UTC_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z$")
ALLOWED_AGENTS = {"cekirdek", "ajan1", "ajan2", "ajan3"}
ALLOWED_MSG_TYPES = {
    "task_request",
    "task_result",
    "permission_request",
    "permission_response",
    "progress_update",
    "error",
    "retry_request",
}


def utc_now_iso() -> str:
    """ISO 8601 UTC zaman damgası üretir."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def verify_no_repo_secrets(repo_root: Path, config: Dict[str, Any]) -> None:
    """Repoda `.env` dosyası veya `config.json` içinde gizli anahtar olmadığını doğrular."""
    env_file = repo_root / ".env"
    if env_file.exists():
        raise RuntimeError(
            "Güvenlik ihlali: Repoda `.env` dosyası bulunamaz. "
            "Ajanlar yalnızca kullanıcının yerel aboneliğiyle çalışmalıdır."
        )

    def _scan_dict(obj: Any, path: str = "") -> None:
        if isinstance(obj, dict):
            for k, v in obj.items():
                key_lower = str(k).lower()
                if key_lower in FORBIDDEN_SECRET_KEYS and v:
                    raise RuntimeError(
                        f"Güvenlik ihlali: config.json içinde gizli anahtar alanı tespit edildi ({path}{k})."
                    )
                _scan_dict(v, f"{path}{k}.")
        elif isinstance(obj, list):
            for idx, item in enumerate(obj):
                _scan_dict(item, f"{path}[{idx}].")

    _scan_dict(config)


def load_config(config_path: Path) -> Dict[str, Any]:
    """Ayar dosyasını yükler ve temel şema doğrulamasını yapar."""
    if not config_path.exists():
        raise FileNotFoundError(f"Ayar dosyası bulunamadı: {config_path}")
    with config_path.open("r", encoding="utf-8") as f:
        config = json.load(f)

    if "active_agent" not in config or "agents" not in config:
        raise ValueError("config.json içinde 'active_agent' ve 'agents' alanları zorunludur.")

    verify_no_repo_secrets(config_path.parent, config)
    return config


def resolve_agent_command(
    config: Dict[str, Any],
    agent_override: Optional[str] = None,
    which_fn: Callable[[str], Optional[str]] = shutil.which,
    repo_root: Optional[Path] = None,
) -> Tuple[str, List[str], Dict[str, Any]]:
    """
    Ayar dosyasından seçilen Zed ACP aracının çalıştırılabilir komutunu çözer.

    Önce `preferred_binaries` (ör. doğrudan kurulu `claude-agent-acp`), ardından
    `command` listesinin ilk elemanı (`npx`, `vibe-acp`, `gemini` vb.) aranır.
    """
    agent_key = agent_override or config["active_agent"]
    agents = config.get("agents", {})
    if agent_key not in agents:
        available = ", ".join(sorted(agents.keys()))
        raise ValueError(f"Bilinmeyen ajan '{agent_key}'. Geçerli seçenekler: {available}")

    agent_cfg = agents[agent_key]
    base_cmd = list(agent_cfg.get("command", []))
    if not base_cmd:
        raise ValueError(f"'{agent_key}' için 'command' tanımı boş olamaz.")

    search_path = None
    if repo_root is not None and which_fn is shutil.which:
        search_path = build_acp_subprocess_env(Path(repo_root))["PATH"]

    def find_binary(binary: str) -> Optional[str]:
        if search_path is not None:
            return which_fn(binary, path=search_path)
        return which_fn(binary)

    for binary in agent_cfg.get("preferred_binaries", []):
        resolved = find_binary(binary)
        if resolved:
            # Eğer binary zaten adaptörün kendisiyse doğrudan başlat
            return agent_key, [resolved], agent_cfg

    head_resolved = find_binary(base_cmd[0])
    if head_resolved:
        return agent_key, [head_resolved] + base_cmd[1:], agent_cfg

    hint = agent_cfg.get("install_hint", "Aracı sistem PATH'ine kurun.")
    raise FileNotFoundError(
        f"Seçili ACP aracı '{agent_key}' sistemde bulunamadı (aranan: {base_cmd[0]}).\n"
        f"Kurulum önerisi: {hint}"
    )


def validate_agent_message(message: Dict[str, Any], expected_seq: Optional[int] = None) -> List[str]:
    """
    `docs/mesaj-bicimi.md` V1-V7 kurallarına göre ajan zarfını doğrular.
    Hata yoksa boş liste döner.
    """
    errors: List[str] = []
    env = message.get("envelope")
    payload = message.get("payload")

    if not isinstance(env, dict):
        return ["envelope alanı eksik veya dict değil."]
    if not isinstance(payload, dict):
        errors.append("payload alanı eksik veya dict değil.")

    # V1: msg_id UUID4
    msg_id = str(env.get("msg_id", ""))
    if not UUID4_RE.match(msg_id):
        errors.append(f"V1: msg_id geçerli UUID4 değil ('{msg_id}').")

    # V2: created_at ISO 8601 UTC
    created_at = str(env.get("created_at", ""))
    if not ISO_UTC_RE.match(created_at):
        errors.append(f"V2: created_at ISO 8601 UTC biçiminde değil ('{created_at}').")

    # V3: source_agent & target_agent
    src = env.get("source_agent")
    dst = env.get("target_agent")
    if src not in ALLOWED_AGENTS:
        errors.append(f"V3: geçersiz source_agent ('{src}').")
    if dst not in ALLOWED_AGENTS:
        errors.append(f"V3: geçersiz target_agent ('{dst}').")

    # V4: seq
    seq = env.get("seq")
    if not isinstance(seq, int) or seq < 1:
        errors.append(f"V4: seq 1 veya büyük tamsayı olmalı ('{seq}').")
    elif expected_seq is not None and seq != expected_seq:
        errors.append(f"V4: beklenen seq={expected_seq}, gelen seq={seq}.")

    # V6: msg_type & payload
    msg_type = env.get("msg_type")
    if msg_type not in ALLOWED_MSG_TYPES:
        errors.append(f"V6: geçersiz msg_type ('{msg_type}').")

    # V7: schema_version
    if env.get("schema_version") != "1.0":
        errors.append(f"V7: desteklenmeyen schema_version ('{env.get('schema_version')}').")

    # V5: task_result tool_trace ve source_ref + içerik sözleşmesi zorunlulukları
    if msg_type == "task_result" and isinstance(payload, dict):
        trace = payload.get("tool_trace")
        if not isinstance(trace, list) or len(trace) == 0:
            errors.append("V5: task_result mesajında tool_trace en az 1 girdi içermelidir.")

        source_ref = payload.get("source_ref")
        if not isinstance(source_ref, dict):
            errors.append("Bölüm 6.1: task_result içinde source_ref alanı zorunludur.")
        else:
            if not source_ref.get("url"):
                errors.append("Bölüm 6.1: source_ref.url boş olamaz.")
            fetched_at = str(source_ref.get("fetched_at", ""))
            if not ISO_UTC_RE.match(fetched_at):
                errors.append(f"Bölüm 6.1: source_ref.fetched_at ISO 8601 UTC değil ('{fetched_at}').")

        output_obj = payload.get("output")
        if isinstance(output_obj, dict):
            bolge_riskleri = output_obj.get("bolge_riskleri")
            if isinstance(bolge_riskleri, list):
                for idx, rec in enumerate(bolge_riskleri):
                    if not isinstance(rec, dict):
                        errors.append(f"Bölüm 3.2: bolge_riskleri[{idx}] dict olmalıdır.")
                        continue
                    for req_field in ("il_anahtari", "ilce", "police_turu", "risk_skoru", "prim_katsayisi", "kaynak", "uretim_zamani"):
                        if rec.get(req_field) in (None, ""):
                            errors.append(f"Bölüm 3.2: bolge_riskleri[{idx}].{req_field} eksik veya boş.")
                    uz = str(rec.get("uretim_zamani", ""))
                    if uz and not ISO_UTC_RE.match(uz):
                        errors.append(f"Bölüm 3.2: bolge_riskleri[{idx}].uretim_zamani ISO 8601 UTC değil.")

            kayitlar = output_obj.get("kayitlar") or payload.get("data")
            if isinstance(kayitlar, list):
                for idx, rec in enumerate(kayitlar):
                    if not isinstance(rec, dict):
                        errors.append(f"Bölüm 3.1: kayıt[{idx}] dict olmalıdır.")
                        continue
                    eksik_alanlar = set(rec.get("eksik_alanlar") or [])
                    for req_field in ("il_anahtari", "kaynak", "uretim_zamani"):
                        if req_field == "il_anahtari" and ("il_anahtari" in eksik_alanlar or (rec.get("il") is None and "il" in eksik_alanlar)):
                            continue
                        if rec.get(req_field) in (None, ""):
                            errors.append(f"Bölüm 3.1: kayıt[{idx}].{req_field} eksik veya boş.")
                    uz = str(rec.get("uretim_zamani", ""))
                    if uz and not ISO_UTC_RE.match(uz):
                        errors.append(f"Bölüm 3.1: kayıt[{idx}].uretim_zamani ISO 8601 UTC değil.")

    return errors


def validate_rejection_envelope(envelope_obj: Dict[str, Any]) -> List[str]:
    """`docs/mesaj-bicimi.md` Bölüm 3.3 (Onay / Red Zarfı) doğrulamasını yapar."""
    errors: List[str] = []
    if not isinstance(envelope_obj, dict):
        return ["Zarf bir JSON nesnesi (dict) olmalıdır."]

    durum = envelope_obj.get("durum")
    if durum not in {"onay", "red"}:
        errors.append(f"Bölüm 3.3: durum 'onay' veya 'red' olmalıdır ('{durum}').")

    hedef = envelope_obj.get("hedef_ajan")
    if durum == "red" and hedef not in {"ajan1", "ajan2"}:
        errors.append(f"Bölüm 3.3: red zarfında hedef_ajan 'ajan1' veya 'ajan2' olmalıdır ('{hedef}').")
    if durum == "onay" and hedef is not None:
        errors.append("Bölüm 3.3: onay zarfında hedef_ajan null olmalıdır.")

    gerekce = envelope_obj.get("gerekce")
    if not isinstance(gerekce, str) or not gerekce.strip():
        errors.append("Bölüm 3.3: gerekce boş olmayan bir metin olmalıdır.")

    sorunlu = envelope_obj.get("sorunlu_alanlar")
    if not isinstance(sorunlu, list):
        errors.append("Bölüm 3.3: sorunlu_alanlar bir liste olmalıdır.")
    elif durum == "red" and len(sorunlu) == 0:
        errors.append("Bölüm 3.3: red zarfında sorunlu_alanlar en az 1 alan içermelidir.")

    return errors


class SessionLogger:
    """ACP oturumundaki tüm mesajları, izin kararlarını ve araç izlerini kaydeder."""

    def __init__(self, logs_dir: Path, agent_key: str, command: List[str], cwd: Path) -> None:
        self.cwd = cwd.resolve()
        self.logs_dir = logs_dir
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        self.run_id = str(uuid.uuid4())
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        safe_agent = re.sub(r"[^a-zA-Z0-9_-]", "_", agent_key)
        self.json_path = self.logs_dir / f"oturum_{safe_agent}_{stamp}.json"
        self.jsonl_path = self.logs_dir / f"oturum_{safe_agent}_{stamp}.jsonl"
        self.record: Dict[str, Any] = {
            "run_id": self.run_id,
            "agent_key": agent_key,
            "command": command,
            "cwd": ".",
            "started_at": utc_now_iso(),
            "finished_at": None,
            "status": "running",
            "session_id": None,
            "agent_info": None,
            "prompt": None,
            "assistant_output": "",
            "tool_calls": [],
            "permissions": [],
            "events": [],
        }

    def log_event(self, event_type: str, data: Any) -> None:
        """Hem bellekteki oturum kaydına hem `.jsonl` akış dosyasına olay yazar."""
        entry = redact_log_value({
            "timestamp": utc_now_iso(),
            "event": event_type,
            "data": data,
        }, self.cwd)
        self.record["events"].append(entry)
        with self.jsonl_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def log_tool_call(self, tool_data: Dict[str, Any]) -> None:
        """Araç çağrısı izini zaman damgasıyla kaydeder."""
        item = redact_log_value({"timestamp": utc_now_iso(), **tool_data}, self.cwd)
        self.record["tool_calls"].append(item)
        self.log_event("tool_call", item)

    def log_permission(self, title: str, options: List[Dict[str, Any]], decision: Dict[str, Any]) -> None:
        """İzin isteği ve kullanıcı onay kararını kaydeder."""
        item = redact_log_value({
            "timestamp": utc_now_iso(),
            "title": title,
            "options": [o.get("optionId") for o in options],
            "decision": decision,
        }, self.cwd)
        self.record["permissions"].append(item)
        self.log_event("permission", item)

    def finalize(self, status: str, assistant_output: str, extra: Optional[Dict[str, Any]] = None) -> Path:
        """Oturum özetini `.json` dosyasına yazar."""
        self.record["finished_at"] = utc_now_iso()
        self.record["status"] = status
        self.record["assistant_output"] = assistant_output
        if extra:
            self.record.update(extra)
        with self.json_path.open("w", encoding="utf-8") as f:
            json.dump(redact_log_value(self.record, self.cwd), f, ensure_ascii=False, indent=2)
        return self.json_path


def default_permission_prompt(params: Dict[str, Any]) -> Dict[str, Any]:
    """
    `session/request_permission` isteğini terminalde kullanıcıya sorar ve
    Zed ACP `RequestPermissionResponse` yapısını döner.
    """
    tool_call = params.get("toolCall", {})
    title = tool_call.get("title") or tool_call.get("name") or "Bilinmeyen araç işlemi"
    kind = tool_call.get("kind", "tool")
    options = params.get("options") or [
        {"optionId": "allow_once", "name": "Bir kez izin ver", "kind": "allow_once"},
        {"optionId": "reject_once", "name": "Reddet", "kind": "reject_once"},
    ]

    safe_print("\n" + "─" * 60)
    safe_print(f"[İZİN İSTEĞİ] ({kind}) {title}")
    raw_input = tool_call.get("rawInput")
    if raw_input:
        safe_print(f"Detay: {json.dumps(raw_input, ensure_ascii=False)}")
    for idx, opt in enumerate(options, start=1):
        safe_print(f"  {idx}) {opt.get('name', opt.get('optionId'))} [{opt.get('optionId')}]")
    safe_print("─" * 60)

    try:
        choice = input(f"Seçiminiz [1-{len(options)}, boş=1, i=iptal]: ").strip().lower()
    except EOFError:
        return {"outcome": {"outcome": "cancelled"}}

    if choice in {"i", "iptal", "cancel", "q"}:
        return {"outcome": {"outcome": "cancelled"}}

    if choice == "":
        selected_idx = 0
    elif choice.isdigit() and 1 <= int(choice) <= len(options):
        selected_idx = int(choice) - 1
    else:
        safe_print("Geçersiz seçim; güvenli varsayılan olarak iptal edildi.")
        return {"outcome": {"outcome": "cancelled"}}

    return {
        "outcome": {
            "outcome": "selected",
            "optionId": options[selected_idx]["optionId"],
        }
    }


class ZedAcpClient:
    """stdin/stdout JSON-RPC 2.0 üzerinden Zed ACP uyumlu ajanları yöneten istemci."""

    def __init__(
        self,
        command: List[str],
        cwd: Path,
        logger: SessionLogger,
        permission_handler: Callable[[Dict[str, Any]], Dict[str, Any]] = default_permission_prompt,
        stream_printer: Callable[[str], None] = lambda text: safe_print(text, end="", flush=True),
        tool_callback: Optional[Callable[[Dict[str, Any]], None]] = None,
        timeout_sec: int = 300,
        require_terminal_permission: bool = True,
        cancel_event: Optional[threading.Event] = None,
        max_total_timeout_sec: Optional[int] = None,
    ) -> None:
        self.command = command
        self.cwd = cwd.resolve()
        self.logger = logger
        self.permission_handler = permission_handler
        self.stream_printer = stream_printer
        self.tool_callback = tool_callback
        self.timeout_sec = timeout_sec
        self.require_terminal_permission = require_terminal_permission
        self.cancel_event = cancel_event
        self.max_total_timeout_sec = max_total_timeout_sec

        self._proc: Optional[subprocess.Popen[str]] = None
        self._msg_queue: queue.Queue[Tuple[str, Any]] = queue.Queue()
        self._next_id = 1
        self._assistant_chunks: List[str] = []
        self._terminals: Dict[str, Dict[str, Any]] = {}
        self._approved_exec_commands: set[str] = set()

    def _check_cancelled(self) -> None:
        if self.cancel_event is not None and self.cancel_event.is_set():
            self.close()
            raise ChainCancelledError("Kullanıcı işlemi iptal etti.")

    def _record_tool_call(self, entry: Dict[str, Any]) -> None:
        self.logger.log_tool_call(entry)
        if self.tool_callback is not None:
            self.tool_callback(dict(entry))

    def start(self) -> None:
        """ACP ajanını alt süreç olarak başlatır ve okuma iş parçacıklarını kurar."""
        self.logger.log_event("process_start", {"command": self.command, "cwd": str(self.cwd)})
        proc_env = build_acp_subprocess_env(self.cwd)
        self._proc = subprocess.Popen(
            self.command,
            cwd=str(self.cwd),
            env=proc_env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )

        threading.Thread(target=self._read_stdout, daemon=True).start()
        threading.Thread(target=self._read_stderr, daemon=True).start()

    def _read_stdout(self) -> None:
        assert self._proc and self._proc.stdout
        for line in self._proc.stdout:
            stripped = line.strip()
            if not stripped:
                continue
            try:
                msg = json.loads(stripped)
                self._msg_queue.put(("rpc", msg))
            except json.JSONDecodeError:
                self._msg_queue.put(("stdout_raw", stripped))
        self._msg_queue.put(("eof", None))

    def _read_stderr(self) -> None:
        assert self._proc and self._proc.stderr
        try:
            for line in self._proc.stderr:
                stripped = line.rstrip()
                if stripped:
                    self.logger.log_event("stderr", stripped)
        except (OSError, ValueError):
            # close() may close stderr while this reader is blocked at EOF.
            return

    def _send_json(self, payload: Dict[str, Any]) -> None:
        assert self._proc and self._proc.stdin
        line = json.dumps(payload, ensure_ascii=False)
        self._proc.stdin.write(line + "\n")
        self._proc.stdin.flush()

    def _send_result(self, req_id: Any, result: Dict[str, Any]) -> None:
        self._send_json({"jsonrpc": "2.0", "id": req_id, "result": result})

    def _send_error(self, req_id: Any, code: int, message: str) -> None:
        self._send_json({"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}})

    def _safe_workspace_path(self, raw_path: str) -> Path:
        candidate = Path(raw_path)
        if not candidate.is_absolute():
            candidate = self.cwd / candidate
        resolved = candidate.resolve()
        if resolved != self.cwd and self.cwd not in resolved.parents:
            raise PermissionError(f"Çalışma dizini dışına erişim engellendi: {raw_path}")
        return resolved

    @staticmethod
    def _start_terminal_reader(proc: subprocess.Popen[str]) -> Tuple[List[str], threading.Lock, Optional[threading.Thread]]:
        chunks: List[str] = []
        lock = threading.Lock()
        if proc.stdout is None:
            return chunks, lock, None

        def _drain() -> None:
            try:
                assert proc.stdout is not None
                for chunk in iter(lambda: proc.stdout.read(4096), ""):
                    with lock:
                        chunks.append(chunk)
            except (OSError, ValueError):
                pass

        reader = threading.Thread(target=_drain, daemon=True)
        reader.start()
        return chunks, lock, reader

    @staticmethod
    def _sync_terminal_output(term: Dict[str, Any]) -> str:
        chunks = term.get("chunks")
        lock = term.get("lock")
        if isinstance(chunks, list) and lock is not None:
            with lock:
                if chunks:
                    term["output"] += "".join(chunks)
                    chunks.clear()
        return term["output"]

    def _wait_terminal_process(self, term: Dict[str, Any], max_deadline: Optional[float] = None) -> int:
        proc: subprocess.Popen[str] = term["proc"]
        wait_sec = max(1, int(self.timeout_sec))
        wait_start = time.monotonic()
        wait_deadline = wait_start + wait_sec
        if max_deadline is not None:
            wait_deadline = min(wait_deadline, max_deadline)

        while True:
            self._check_cancelled()
            now = time.monotonic()
            remaining = wait_deadline - now
            if remaining <= 0:
                if proc.poll() is None:
                    proc.kill()
                    try:
                        proc.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        pass
                reader = term.get("reader")
                if reader is not None:
                    reader.join(timeout=1)
                self._sync_terminal_output(term)
                if max_deadline is not None and now >= max_deadline:
                    raise TimeoutError(
                        f"Terminal komutu toplam {max(1, int(self.timeout_sec)) * 3} sn üst sınırını aştı."
                    )
                raise TimeoutError(f"Terminal komutu {wait_sec} sn içinde tamamlanmadı.")
            try:
                proc.wait(timeout=min(0.2, remaining))
                break
            except subprocess.TimeoutExpired:
                continue

        reader = term.get("reader")
        if reader is not None:
            reader.join(timeout=2)
        self._sync_terminal_output(term)
        return proc.returncode

    def _handle_server_request(self, msg: Dict[str, Any], max_deadline: Optional[float] = None) -> None:
        req_id = msg.get("id")
        method = msg.get("method", "")
        params = msg.get("params") or {}
        self.logger.log_event("agent_request", {"id": req_id, "method": method, "params": params})

        try:
            if method == "session/request_permission":
                tool_call = params.get("toolCall", {})
                title = tool_call.get("title") or tool_call.get("name") or method
                options = params.get("options") or []
                decision = self.permission_handler(params)
                self._check_cancelled()
                self.logger.log_permission(title, options, decision)
                if is_permission_allowed(decision):
                    raw_cmd = (tool_call.get("rawInput") or {}).get("command")
                    if isinstance(raw_cmd, str) and raw_cmd.strip():
                        self._approved_exec_commands.add(raw_cmd.strip())
                self._send_result(req_id, decision)
                return

            if method == "fs/read_text_file":
                target = self._safe_workspace_path(params["path"])
                content = target.read_text(encoding="utf-8", errors="replace")
                line_start = params.get("line")
                limit = params.get("limit")
                if line_start is not None or limit is not None:
                    lines = content.splitlines(keepends=True)
                    start_idx = max(0, (int(line_start) - 1) if line_start is not None else 0)
                    end_idx = (start_idx + int(limit)) if limit is not None else None
                    content = "".join(lines[start_idx:end_idx])
                self._record_tool_call({
                    "tool": "fs/read_text_file",
                    "path": str(target),
                    "line": line_start,
                    "limit": limit,
                    "exit_code": 0,
                })
                self._send_result(req_id, {"content": content})
                return

            if method == "fs/write_text_file":
                target = self._safe_workspace_path(params["path"])
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(params.get("content", ""), encoding="utf-8")
                self._record_tool_call({"tool": "fs/write_text_file", "path": str(target), "exit_code": 0})
                self._send_result(req_id, {})
                return

            if method == "terminal/create":
                term_id = f"term_{uuid.uuid4().hex[:8]}"
                cmd = params["command"]
                args = params.get("args") or []
                full_cmd, uses_shell = prepare_terminal_command(cmd, args)
                cmd_str = full_cmd if isinstance(full_cmd, str) else " ".join(full_cmd)
                if self.require_terminal_permission and (
                    uses_shell or cmd_str.strip() not in self._approved_exec_commands
                ):
                    gate_title = (
                        f"Kabuk (shell) terminal komutu izni: {cmd_str}"
                        if uses_shell
                        else f"Terminal komutu çalıştırma izni: {cmd_str}"
                    )
                    gate_params = {
                        "sessionId": self.logger.record.get("session_id") or self.logger.run_id,
                        "toolCall": {
                            "toolCallId": term_id,
                            "title": gate_title,
                            "kind": "execute",
                            "rawInput": {"command": cmd_str, "shell": uses_shell},
                        },
                        "options": [
                            {"optionId": "allow_once", "name": "Komuta izin ver", "kind": "allow_once"},
                            {"optionId": "reject_once", "name": "Komutu reddet", "kind": "reject_once"},
                        ],
                    }
                    decision = self.permission_handler(gate_params)
                    self.logger.log_permission(gate_title, gate_params["options"], decision)
                    if not is_permission_allowed(decision):
                        raise PermissionError(f"Terminal komutu kullanıcı tarafından reddedildi: {cmd_str}")

                proc = subprocess.Popen(
                    full_cmd,
                    cwd=str(self.cwd),
                    env=build_acp_subprocess_env(self.cwd),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    shell=uses_shell,
                )
                chunks, chunk_lock, reader = self._start_terminal_reader(proc)
                self._terminals[term_id] = {
                    "proc": proc,
                    "output": "",
                    "chunks": chunks,
                    "lock": chunk_lock,
                    "reader": reader,
                    "command": full_cmd,
                }
                self._record_tool_call({
                    "tool": "terminal/create",
                    "command": full_cmd,
                    "shell": uses_shell,
                    "terminalId": term_id,
                })
                self._send_result(req_id, {"terminalId": term_id})
                return

            if method == "terminal/wait_for_exit":
                term = self._terminals[params["terminalId"]]
                exit_code = self._wait_terminal_process(term, max_deadline=max_deadline)
                self._record_tool_call({
                    "tool": "terminal/wait_for_exit",
                    "terminalId": params["terminalId"],
                    "exit_code": exit_code,
                })
                self._send_result(req_id, {"exitCode": exit_code})
                return

            if method == "terminal/output":
                term = self._terminals[params["terminalId"]]
                self._sync_terminal_output(term)
                self._send_result(req_id, {"output": term["output"], "truncated": False})
                return

            if method == "terminal/kill":
                term = self._terminals[params["terminalId"]]
                term["proc"].kill()
                self._send_result(req_id, {})
                return

            if method == "terminal/release":
                self._terminals.pop(params["terminalId"], None)
                self._send_result(req_id, {})
                return

            self._send_error(req_id, -32601, f"Desteklenmeyen istemci metodu: {method}")
        except ChainCancelledError:
            raise
        except TimeoutError as exc:
            self.logger.log_event("client_handler_error", {"method": method, "error": str(exc)})
            self._send_error(req_id, -32000, str(exc))
            if max_deadline is not None and time.monotonic() >= max_deadline:
                raise
        except Exception as exc:
            self.logger.log_event("client_handler_error", {"method": method, "error": str(exc)})
            self._send_error(req_id, -32000, str(exc))

    def _handle_notification(self, msg: Dict[str, Any]) -> None:
        method = msg.get("method", "")
        params = msg.get("params") or {}
        if method != "session/update":
            self.logger.log_event("notification", msg)
            return

        update = params.get("update") or {}
        kind = update.get("sessionUpdate", "")

        if kind == "agent_message_chunk":
            content = update.get("content") or {}
            text = content.get("text", "")
            if text:
                self._assistant_chunks.append(text)
                self.stream_printer(text)
        elif kind in {"tool_call", "tool_call_update"}:
            title = update.get("title") or update.get("toolCallId") or "araç"
            status = update.get("status", "")
            safe_print(f"\n[ARAÇ: {kind}] {title} ({status})", flush=True)
            self._record_tool_call({
                "tool": kind,
                "toolCallId": update.get("toolCallId"),
                "title": title,
                "status": status,
            })
        elif kind == "plan":
            entries = update.get("entries", [])
            safe_print(f"\n[PLAN] {len(entries)} adım güncellendi.", flush=True)
            self.logger.log_event("plan_update", entries)
        else:
            self.logger.log_event("session_update", update)

    def call(self, method: str, params: Dict[str, Any]) -> Dict[str, Any]:
        """JSON-RPC isteği gönderir; yanıt gelene dek ara bildirimleri ve izin isteklerini işler."""
        req_id = self._next_id
        self._next_id += 1
        self._send_json({"jsonrpc": "2.0", "id": req_id, "method": method, "params": params})
        self.logger.log_event("client_request", {"id": req_id, "method": method})

        idle_sec = max(1, int(self.timeout_sec))
        max_total_sec = max(idle_sec * 3, idle_sec, int(self.max_total_timeout_sec or 0))
        start_time = time.monotonic()
        idle_deadline = start_time + idle_sec
        max_deadline = start_time + max_total_sec
        while True:
            self._check_cancelled()
            now = time.monotonic()
            deadline = min(idle_deadline, max_deadline)
            if now >= deadline:
                elapsed = int(round(now - start_time))
                if now >= max_deadline:
                    raise TimeoutError(
                        f"ACP '{method}' isteği toplam {max_total_sec} sn üst sınırını aştı."
                    )
                raise TimeoutError(
                    f"ACP '{method}' isteği {idle_sec} sn boyunca etkinlik olmadan yanıtlanmadı (toplam {elapsed} sn)."
                )

            remaining = max(0.1, deadline - now)
            try:
                kind, payload = self._msg_queue.get(timeout=min(0.5, remaining))
            except queue.Empty:
                continue

            if kind == "eof":
                rc = self._proc.poll() if self._proc else None
                raise RuntimeError(f"ACP alt süreci beklenmedik biçimde sonlandı (exit_code={rc}).")
            if kind == "stdout_raw":
                self.logger.log_event("stdout_raw", payload)
                idle_deadline = time.monotonic() + idle_sec
                continue

            msg: Dict[str, Any] = payload
            if "id" in msg and msg["id"] == req_id and ("result" in msg or "error" in msg):
                if "error" in msg:
                    raise RuntimeError(f"ACP hatası ({method}): {msg['error']}")
                return msg["result"]

            if "method" in msg and "id" in msg:
                self._handle_server_request(msg, max_deadline=max_deadline)
                now_after = time.monotonic()
                if now_after >= max_deadline:
                    raise TimeoutError(
                        f"ACP '{method}' isteği toplam {max_total_sec} sn üst sınırını aştı."
                    )
                idle_deadline = now_after + idle_sec
            elif "method" in msg:
                self._handle_notification(msg)
                idle_deadline = time.monotonic() + idle_sec

    def run_session(self, prompt_text: str, session_mode: Optional[str] = None) -> Dict[str, Any]:
        """initialize -> session/new -> (opsiyonel session/set_mode) -> session/prompt akışını uçtan uca yürütür."""
        self.start()
        try:
            init_res = self.call(
                "initialize",
                {
                    "protocolVersion": 1,
                    "clientCapabilities": {
                        "fs": {"readTextFile": True, "writeTextFile": True},
                        "terminal": True,
                    },
                    "clientInfo": {
                        "name": "emin-sigorta-cekirdek",
                        "title": "EMİN SİGORTA Çekirdek ve Arayüz",
                        "version": "0.1.0",
                    },
                },
            )
            self.logger.record["agent_info"] = init_res.get("agentInfo")
            self.logger.log_event("initialized", init_res)

            sess_res = self.call(
                "session/new",
                {"cwd": str(self.cwd), "mcpServers": []},
            )
            session_id = sess_res["sessionId"]
            self.logger.record["session_id"] = session_id
            self.logger.log_event("session_created", {"sessionId": session_id, "modes": sess_res.get("modes")})

            available_modes = {
                m.get("id")
                for m in ((sess_res.get("modes") or {}).get("availableModes") or [])
                if isinstance(m, dict) and m.get("id")
            }
            if session_mode and session_mode in available_modes:
                self.call(
                    "session/set_mode",
                    {"sessionId": session_id, "modeId": session_mode},
                )
                self.logger.log_event("session_mode_set", {"sessionId": session_id, "modeId": session_mode})

            self.logger.record["prompt"] = prompt_text
            prompt_res = self.call(
                "session/prompt",
                {
                    "sessionId": session_id,
                    "prompt": [{"type": "text", "text": prompt_text}],
                },
            )
            assistant_text = "".join(self._assistant_chunks).strip()
            log_path = self.logger.finalize(
                status=prompt_res.get("stopReason", "completed"),
                assistant_output=assistant_text,
            )
            return {
                "session_id": session_id,
                "agent_info": init_res.get("agentInfo"),
                "stop_reason": prompt_res.get("stopReason"),
                "assistant_output": assistant_text,
                "log_path": str(log_path),
            }
        except Exception as exc:
            self.logger.finalize(
                status="failed",
                assistant_output="".join(self._assistant_chunks).strip(),
                extra={"error": str(exc)},
            )
            raise
        finally:
            self.close()

    def close(self) -> None:
        """Açık alt süreç ve terminalleri temizler."""
        for term in list(self._terminals.values()):
            proc = term.get("proc")
            if proc is not None:
                if proc.poll() is None:
                    proc.kill()
                    try:
                        proc.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        pass
                if proc.stdout and not proc.stdout.closed:
                    try:
                        proc.stdout.close()
                    except OSError:
                        pass
            reader = term.get("reader")
            if reader is not None:
                reader.join(timeout=1)
        self._terminals.clear()

        if self._proc:
            if self._proc.poll() is None:
                if self._proc.stdin:
                    try:
                        self._proc.stdin.close()
                    except OSError:
                        pass
                try:
                    self._proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    self._proc.kill()
                    self._proc.wait(timeout=2)
            for stream in (self._proc.stdin, self._proc.stdout, self._proc.stderr):
                if stream and not stream.closed:
                    try:
                        stream.close()
                    except OSError:
                        pass


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="EMİN SİGORTA — Zed ACP Çekirdek ve Oturum Kaydedici"
    )
    parser.add_argument("--config", default="config.json", help="Ayar dosyası yolu (varsayılan: config.json)")
    parser.add_argument("--agent", default=None, help="config.json içindeki active_agent değerini geçersiz kılar")
    parser.add_argument("--prompt", default=None, help="Ajana gönderilecek test/iş istemi")
    parser.add_argument("--check", action="store_true", help="Ayar dosyasını, gizli anahtar yasağını ve ACP araçlarını kontrol eder")
    parser.add_argument("--validate-message", default=None, help="Bir JSON mesaj dosyasını docs/mesaj-bicimi.md V1-V7 kurallarıyla doğrular")
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)

    if args.validate_message:
        msg_path = Path(args.validate_message)
        with msg_path.open("r", encoding="utf-8") as f:
            data = json.load(f)
        if "durum" in data and "envelope" not in data:
            errs = validate_rejection_envelope(data)
        else:
            errs = validate_agent_message(data)
        if errs:
            print("DOĞRULAMA HATALARI:")
            for err in errs:
                print(f"  - {err}")
            return 1
        print(f"OK: {msg_path} ortak mesaj biçimine uygundur.")
        return 0

    config_path = Path(args.config).resolve()
    config = load_config(config_path)

    if args.check:
        print(f"Ayar dosyası geçerli ve gizli anahtar içermiyor: {config_path}")
        print(f"Varsayılan aktif ajan: {config['active_agent']}")
        for key in config["agents"]:
            try:
                _, cmd, _ = resolve_agent_command(config, key, repo_root=config_path.parent)
                print(f"  [HAZIR]   {key:14} -> {' '.join(cmd)}")
            except FileNotFoundError as exc:
                print(f"  [KURULMADI] {key:12} -> {str(exc).splitlines()[0]}")
        return 0

    agent_key, command, agent_cfg = resolve_agent_command(config, args.agent, repo_root=config_path.parent)
    session_cfg = config.get("session", {})
    cwd = (config_path.parent / session_cfg.get("cwd", ".")).resolve()
    logs_dir = (config_path.parent / session_cfg.get("logs_dir", "logs")).resolve()
    timeout_sec = int(session_cfg.get("timeout_sec", 300))
    prompt_text = args.prompt or config.get("default_prompt", "Merhaba, çalışma dizinini özetle.")

    print(f"=== EMİN SİGORTA Çekirdek (Zed ACP) ===")
    print(f"Ajan:  {agent_key} ({agent_cfg.get('title', '')})")
    print(f"Komut: {' '.join(command)}")
    print(f"Dizin: {cwd}\n")

    logger = SessionLogger(logs_dir=logs_dir, agent_key=agent_key, command=command, cwd=cwd)
    client = ZedAcpClient(command=command, cwd=cwd, logger=logger, timeout_sec=timeout_sec)
    result = client.run_session(prompt_text)

    print("\n\n=== OTURUM TAMAMLANDI ===")
    print(f"Bitiş nedeni: {result['stop_reason']}")
    print(f"Oturum kaydı: {result['log_path']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
