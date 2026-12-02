#!/usr/bin/env python3
"""
EMÄ°N SÄ°GORTA (Grup D) â€” Ã‡ekirdek ve ArayÃ¼z: Zed ACP Ä°stemcisi ve Oturum Kaydedici.

Zed Agent Client Protocol (https://agentclientprotocol.com) standardÄ±nÄ± kullanarak
`config.json` iÃ§inden seÃ§ilen ACP uyumlu ajanÄ± alt sÃ¼reÃ§ (stdin/stdout JSON-RPC 2.0)
olarak baÅŸlatÄ±r; `initialize` -> `session/new` -> `session/prompt` akÄ±ÅŸÄ±nÄ± yÃ¼rÃ¼tÃ¼r,
`session/request_permission` izin isteklerini kullanÄ±cÄ±ya sorar ve tÃ¼m araÃ§/komut
izlerini `logs/` dizinine zaman damgasÄ±yla kaydeder.

GÃ¼venlik KuralÄ±: Kodda ve ayarlarda hiÃ§bir API anahtarÄ± veya `.env` dosyasÄ± bulunmaz;
ajanlar kullanÄ±cÄ±nÄ±n kendi yerel aboneliÄŸiyle Ã§alÄ±ÅŸÄ±r.
"""

from __future__ import annotations

import argparse
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from acp_readonly_mcp import read_repo_file, read_repo_file_tool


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
    """ISO 8601 UTC zaman damgasÄ± Ã¼retir."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def verify_no_repo_secrets(repo_root: Path, config: Dict[str, Any]) -> None:
    """Repoda `.env` dosyasÄ± veya `config.json` iÃ§inde gizli anahtar olmadÄ±ÄŸÄ±nÄ± doÄŸrular."""
    env_file = repo_root / ".env"
    if env_file.exists():
        raise RuntimeError(
            "GÃ¼venlik ihlali: Repoda `.env` dosyasÄ± bulunamaz. "
            "Ajanlar yalnÄ±zca kullanÄ±cÄ±nÄ±n yerel aboneliÄŸiyle Ã§alÄ±ÅŸmalÄ±dÄ±r."
        )

    def _scan_dict(obj: Any, path: str = "") -> None:
        if isinstance(obj, dict):
            for k, v in obj.items():
                key_lower = str(k).lower()
                if key_lower in FORBIDDEN_SECRET_KEYS and v:
                    raise RuntimeError(
                        f"GÃ¼venlik ihlali: config.json iÃ§inde gizli anahtar alanÄ± tespit edildi ({path}{k})."
                    )
                _scan_dict(v, f"{path}{k}.")
        elif isinstance(obj, list):
            for idx, item in enumerate(obj):
                _scan_dict(item, f"{path}[{idx}].")

    _scan_dict(config)


def load_config(config_path: Path) -> Dict[str, Any]:
    """Ayar dosyasÄ±nÄ± yÃ¼kler ve temel ÅŸema doÄŸrulamasÄ±nÄ± yapar."""
    if not config_path.exists():
        raise FileNotFoundError(f"Ayar dosyasÄ± bulunamadÄ±: {config_path}")
    with config_path.open("r", encoding="utf-8") as f:
        config = json.load(f)

    if "active_agent" not in config or "agents" not in config:
        raise ValueError("config.json iÃ§inde 'active_agent' ve 'agents' alanlarÄ± zorunludur.")

    verify_no_repo_secrets(config_path.parent, config)
    return config


def resolve_agent_command(
    config: Dict[str, Any],
    agent_override: Optional[str] = None,
    which_fn: Callable[[str], Optional[str]] = shutil.which,
) -> Tuple[str, List[str], Dict[str, Any]]:
    """
    Ayar dosyasÄ±ndan seÃ§ilen Zed ACP aracÄ±nÄ±n Ã§alÄ±ÅŸtÄ±rÄ±labilir komutunu Ã§Ã¶zer.

    Ã–nce `preferred_binaries` (Ã¶r. doÄŸrudan kurulu `claude-agent-acp`), ardÄ±ndan
    `command` listesinin ilk elemanÄ± (`npx`, `vibe-acp`, `gemini` vb.) aranÄ±r.
    """
    agent_key = agent_override or config["active_agent"]
    agents = config.get("agents", {})
    if agent_key not in agents:
        available = ", ".join(sorted(agents.keys()))
        raise ValueError(f"Bilinmeyen ajan '{agent_key}'. GeÃ§erli seÃ§enekler: {available}")

    agent_cfg = agents[agent_key]
    base_cmd = list(agent_cfg.get("command", []))
    if not base_cmd:
        raise ValueError(f"'{agent_key}' iÃ§in 'command' tanÄ±mÄ± boÅŸ olamaz.")

    for binary in agent_cfg.get("preferred_binaries", []):
        resolved = which_fn(binary)
        if resolved:
            # EÄŸer binary zaten adaptÃ¶rÃ¼n kendisiyse doÄŸrudan baÅŸlat
            return agent_key, [resolved], agent_cfg

    head_resolved = which_fn(base_cmd[0])
    if head_resolved:
        return agent_key, [head_resolved] + base_cmd[1:], agent_cfg

    hint = agent_cfg.get("install_hint", "AracÄ± sistem PATH'ine kurun.")
    raise FileNotFoundError(
        f"SeÃ§ili ACP aracÄ± '{agent_key}' sistemde bulunamadÄ± (aranan: {base_cmd[0]}).\n"
        f"Kurulum Ã¶nerisi: {hint}"
    )


def validate_agent_message(message: Dict[str, Any], expected_seq: Optional[int] = None) -> List[str]:
    """
    `docs/mesaj-bicimi.md` V1-V7 kurallarÄ±na gÃ¶re ajan zarfÄ±nÄ± doÄŸrular.
    Hata yoksa boÅŸ liste dÃ¶ner.
    """
    errors: List[str] = []
    env = message.get("envelope")
    payload = message.get("payload")

    if not isinstance(env, dict):
        return ["envelope alanÄ± eksik veya dict deÄŸil."]
    if not isinstance(payload, dict):
        errors.append("payload alanÄ± eksik veya dict deÄŸil.")

    # V1: msg_id UUID4
    msg_id = str(env.get("msg_id", ""))
    if not UUID4_RE.match(msg_id):
        errors.append(f"V1: msg_id geÃ§erli UUID4 deÄŸil ('{msg_id}').")

    # V2: created_at ISO 8601 UTC
    created_at = str(env.get("created_at", ""))
    if not ISO_UTC_RE.match(created_at):
        errors.append(f"V2: created_at ISO 8601 UTC biÃ§iminde deÄŸil ('{created_at}').")

    # V3: source_agent & target_agent
    src = env.get("source_agent")
    dst = env.get("target_agent")
    if src not in ALLOWED_AGENTS:
        errors.append(f"V3: geÃ§ersiz source_agent ('{src}').")
    if dst not in ALLOWED_AGENTS:
        errors.append(f"V3: geÃ§ersiz target_agent ('{dst}').")

    # V4: seq
    seq = env.get("seq")
    if not isinstance(seq, int) or seq < 1:
        errors.append(f"V4: seq 1 veya bÃ¼yÃ¼k tamsayÄ± olmalÄ± ('{seq}').")
    elif expected_seq is not None and seq != expected_seq:
        errors.append(f"V4: beklenen seq={expected_seq}, gelen seq={seq}.")

    # V6: msg_type & payload
    msg_type = env.get("msg_type")
    if msg_type not in ALLOWED_MSG_TYPES:
        errors.append(f"V6: geÃ§ersiz msg_type ('{msg_type}').")

    # V7: schema_version
    if env.get("schema_version") != "1.0":
        errors.append(f"V7: desteklenmeyen schema_version ('{env.get('schema_version')}').")

    # V5: task_result tool_trace ve source_ref + iÃ§erik sÃ¶zleÅŸmesi zorunluluklarÄ±
    if msg_type == "task_result" and isinstance(payload, dict):
        trace = payload.get("tool_trace")
        if not isinstance(trace, list) or len(trace) == 0:
            errors.append("V5: task_result mesajÄ±nda tool_trace en az 1 girdi iÃ§ermelidir.")

        source_ref = payload.get("source_ref")
        if not isinstance(source_ref, dict):
            errors.append("BÃ¶lÃ¼m 6.1: task_result iÃ§inde source_ref alanÄ± zorunludur.")
        else:
            if not source_ref.get("url"):
                errors.append("BÃ¶lÃ¼m 6.1: source_ref.url boÅŸ olamaz.")
            fetched_at = str(source_ref.get("fetched_at", ""))
            if not ISO_UTC_RE.match(fetched_at):
                errors.append(f"BÃ¶lÃ¼m 6.1: source_ref.fetched_at ISO 8601 UTC deÄŸil ('{fetched_at}').")

        output_obj = payload.get("output")
        if isinstance(output_obj, dict):
            bolge_riskleri = output_obj.get("bolge_riskleri")
            if isinstance(bolge_riskleri, list):
                for idx, rec in enumerate(bolge_riskleri):
                    if not isinstance(rec, dict):
                        errors.append(f"BÃ¶lÃ¼m 3.2: bolge_riskleri[{idx}] dict olmalÄ±dÄ±r.")
                        continue
                    for req_field in ("il_anahtari", "ilce", "police_turu", "risk_skoru", "prim_katsayisi", "kaynak", "uretim_zamani"):
                        if rec.get(req_field) in (None, ""):
                            errors.append(f"BÃ¶lÃ¼m 3.2: bolge_riskleri[{idx}].{req_field} eksik veya boÅŸ.")
                    uz = str(rec.get("uretim_zamani", ""))
                    if uz and not ISO_UTC_RE.match(uz):
                        errors.append(f"BÃ¶lÃ¼m 3.2: bolge_riskleri[{idx}].uretim_zamani ISO 8601 UTC deÄŸil.")

            kayitlar = output_obj.get("kayitlar") or payload.get("data")
            if isinstance(kayitlar, list):
                for idx, rec in enumerate(kayitlar):
                    if not isinstance(rec, dict):
                        errors.append(f"BÃ¶lÃ¼m 3.1: kayÄ±t[{idx}] dict olmalÄ±dÄ±r.")
                        continue
                    for req_field in ("il_anahtari", "kaynak", "uretim_zamani"):
                        if rec.get(req_field) in (None, ""):
                            errors.append(f"BÃ¶lÃ¼m 3.1: kayÄ±t[{idx}].{req_field} eksik veya boÅŸ.")
                    uz = str(rec.get("uretim_zamani", ""))
                    if uz and not ISO_UTC_RE.match(uz):
                        errors.append(f"BÃ¶lÃ¼m 3.1: kayÄ±t[{idx}].uretim_zamani ISO 8601 UTC deÄŸil.")

    return errors


def validate_rejection_envelope(envelope_obj: Dict[str, Any]) -> List[str]:
    """`docs/mesaj-bicimi.md` BÃ¶lÃ¼m 3.3 (Onay / Red ZarfÄ±) doÄŸrulamasÄ±nÄ± yapar."""
    errors: List[str] = []
    if not isinstance(envelope_obj, dict):
        return ["Zarf bir JSON nesnesi (dict) olmalÄ±dÄ±r."]

    durum = envelope_obj.get("durum")
    if durum not in {"onay", "red"}:
        errors.append(f"BÃ¶lÃ¼m 3.3: durum 'onay' veya 'red' olmalÄ±dÄ±r ('{durum}').")

    hedef = envelope_obj.get("hedef_ajan")
    if durum == "red" and hedef not in {"ajan1", "ajan2"}:
        errors.append(f"BÃ¶lÃ¼m 3.3: red zarfÄ±nda hedef_ajan 'ajan1' veya 'ajan2' olmalÄ±dÄ±r ('{hedef}').")
    if durum == "onay" and hedef is not None:
        errors.append("BÃ¶lÃ¼m 3.3: onay zarfÄ±nda hedef_ajan null olmalÄ±dÄ±r.")

    gerekce = envelope_obj.get("gerekce")
    if not isinstance(gerekce, str) or not gerekce.strip():
        errors.append("BÃ¶lÃ¼m 3.3: gerekce boÅŸ olmayan bir metin olmalÄ±dÄ±r.")

    sorunlu = envelope_obj.get("sorunlu_alanlar")
    if not isinstance(sorunlu, list):
        errors.append("BÃ¶lÃ¼m 3.3: sorunlu_alanlar bir liste olmalÄ±dÄ±r.")
    elif durum == "red" and len(sorunlu) == 0:
        errors.append("BÃ¶lÃ¼m 3.3: red zarfÄ±nda sorunlu_alanlar en az 1 alan iÃ§ermelidir.")

    return errors


class SessionLogger:
    """ACP oturumundaki tÃ¼m mesajlarÄ±, izin kararlarÄ±nÄ± ve araÃ§ izlerini kaydeder."""

    def __init__(self, logs_dir: Path, agent_key: str, command: List[str], cwd: Path) -> None:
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
            "cwd": str(cwd),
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
        """Hem bellekteki oturum kaydÄ±na hem `.jsonl` akÄ±ÅŸ dosyasÄ±na olay yazar."""
        entry = {
            "timestamp": utc_now_iso(),
            "event": event_type,
            "data": data,
        }
        self.record["events"].append(entry)
        with self.jsonl_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def log_tool_call(self, tool_data: Dict[str, Any]) -> None:
        """AraÃ§ Ã§aÄŸrÄ±sÄ± izini zaman damgasÄ±yla kaydeder."""
        item = {"timestamp": utc_now_iso(), **tool_data}
        self.record["tool_calls"].append(item)
        self.log_event("tool_call", item)

    def log_permission(self, title: str, options: List[Dict[str, Any]], decision: Dict[str, Any]) -> None:
        """Ä°zin isteÄŸi ve kullanÄ±cÄ± onay kararÄ±nÄ± kaydeder."""
        item = {
            "timestamp": utc_now_iso(),
            "title": title,
            "options": [o.get("optionId") for o in options],
            "decision": decision,
        }
        self.record["permissions"].append(item)
        self.log_event("permission", item)

    def finalize(self, status: str, assistant_output: str, extra: Optional[Dict[str, Any]] = None) -> Path:
        """Oturum Ã¶zetini `.json` dosyasÄ±na yazar."""
        self.record["finished_at"] = utc_now_iso()
        self.record["status"] = status
        self.record["assistant_output"] = assistant_output
        if extra:
            self.record.update(extra)
        with self.json_path.open("w", encoding="utf-8") as f:
            json.dump(self.record, f, ensure_ascii=False, indent=2)
        return self.json_path


def default_permission_prompt(params: Dict[str, Any]) -> Dict[str, Any]:
    """
    `session/request_permission` isteÄŸini terminalde kullanÄ±cÄ±ya sorar ve
    Zed ACP `RequestPermissionResponse` yapÄ±sÄ±nÄ± dÃ¶ner.
    """
    tool_call = params.get("toolCall", {})
    title = tool_call.get("title") or tool_call.get("name") or "Bilinmeyen araÃ§ iÅŸlemi"
    kind = tool_call.get("kind", "tool")
    options = params.get("options") or [
        {"optionId": "allow_once", "name": "Bir kez izin ver", "kind": "allow_once"},
        {"optionId": "reject_once", "name": "Reddet", "kind": "reject_once"},
    ]

    print("\n" + "â”€" * 60)
    print(f"[Ä°ZÄ°N Ä°STEÄÄ°] ({kind}) {title}")
    raw_input = tool_call.get("rawInput")
    if raw_input:
        print(f"Detay: {json.dumps(raw_input, ensure_ascii=False)}")
    for idx, opt in enumerate(options, start=1):
        print(f"  {idx}) {opt.get('name', opt.get('optionId'))} [{opt.get('optionId')}]")
    print("â”€" * 60)

    try:
        choice = input(f"SeÃ§iminiz [1-{len(options)}, boÅŸ=1, i=iptal]: ").strip().lower()
    except EOFError:
        return {"outcome": {"outcome": "cancelled"}}

    if choice in {"i", "iptal", "cancel", "q"}:
        return {"outcome": {"outcome": "cancelled"}}

    if choice == "":
        selected_idx = 0
    elif choice.isdigit() and 1 <= int(choice) <= len(options):
        selected_idx = int(choice) - 1
    else:
        print("GeÃ§ersiz seÃ§im; gÃ¼venli varsayÄ±lan olarak iptal edildi.")
        return {"outcome": {"outcome": "cancelled"}}

    return {
        "outcome": {
            "outcome": "selected",
            "optionId": options[selected_idx]["optionId"],
        }
    }


class ZedAcpClient:
    """stdin/stdout JSON-RPC 2.0 Ã¼zerinden Zed ACP uyumlu ajanlarÄ± yÃ¶neten istemci."""

    def __init__(
        self,
        command: List[str],
        cwd: Path,
        logger: SessionLogger,
        permission_handler: Callable[[Dict[str, Any]], Dict[str, Any]] = default_permission_prompt,
        stream_printer: Callable[[str], None] = lambda text: print(text, end="", flush=True),
        timeout_sec: int = 180,
        mcp_servers: Optional[List[Dict[str, Any]]] = None,
    ) -> None:
        self.command = command
        self.cwd = cwd.resolve()
        self.logger = logger
        self.permission_handler = permission_handler
        self.stream_printer = stream_printer
        self.timeout_sec = timeout_sec
        self.mcp_servers = list(mcp_servers or [])
        self.mcp_server_id = "emin-sigorta-repo-files"

        self._proc: Optional[subprocess.Popen[str]] = None
        self._msg_queue: queue.Queue[Tuple[str, Any]] = queue.Queue()
        self._next_id = 1
        self._assistant_chunks: List[str] = []
        self._terminals: Dict[str, Dict[str, Any]] = {}

    def start(self) -> None:
        """ACP ajanÄ±nÄ± alt sÃ¼reÃ§ olarak baÅŸlatÄ±r ve okuma iÅŸ parÃ§acÄ±klarÄ±nÄ± kurar."""
        self.logger.log_event("process_start", {"command": self.command, "cwd": str(self.cwd)})
        self._proc = subprocess.Popen(
            self.command,
            cwd=str(self.cwd),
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
        for line in self._proc.stderr:
            stripped = line.rstrip()
            if stripped:
                self.logger.log_event("stderr", stripped)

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
            raise PermissionError(f"Ã‡alÄ±ÅŸma dizini dÄ±ÅŸÄ±na eriÅŸim engellendi: {raw_path}")
        return resolved

    def _handle_server_request(self, msg: Dict[str, Any]) -> None:
        req_id = msg.get("id")
        method = msg.get("method", "")
        params = msg.get("params") or {}
        self.logger.log_event("agent_request", {"id": req_id, "method": method, "params": params})

        try:
            if method == "mcp/message":
                if params.get("serverId") != self.mcp_server_id:
                    self._send_error(req_id, -32602, "Bilinmeyen MCP sunucusu.")
                    return
                mcp_method = params.get("method")
                mcp_params = params.get("params") or {}
                server_info = {"io.modelcontextprotocol/serverInfo": {"name": "emin-sigorta-repo-files", "version": "1.0.0"}}
                if mcp_method == "server/discover":
                    self._send_result(req_id, {"result": {
                        "resultType": "complete",
                        "supportedVersions": ["2026-07-28"],
                        "capabilities": {"tools": {"listChanged": False}},
                        "_meta": server_info,
                        "ttlMs": 0,
                        "cacheScope": "private",
                    }})
                    return
                if mcp_method == "tools/list":
                    self._send_result(req_id, {"result": {
                        "resultType": "complete",
                        "tools": [read_repo_file_tool()],
                        "ttlMs": 0,
                        "cacheScope": "private",
                        "_meta": server_info,
                    }})
                    return
                if mcp_method == "tools/call" and (mcp_params.get("name") == "read_repo_file"):
                    relative = mcp_params.get("arguments", {}).get("path", "")
                    try:
                        if not isinstance(relative, str) or not relative.strip():
                            raise ValueError("A non-empty repository-relative path is required.")
                        content = read_repo_file(self.cwd, relative)
                        self.logger.log_tool_call({"tool": "mcp/read_repo_file", "path": Path(relative).as_posix(), "exit_code": 0})
                        tool_result = {"resultType": "complete", "content": [{"type": "text", "text": content}], "isError": False, "_meta": server_info}
                    except (OSError, UnicodeError, ValueError) as exc:
                        self.logger.log_tool_call({"tool": "mcp/read_repo_file", "path": str(relative), "exit_code": 1, "error": str(exc)})
                        tool_result = {"resultType": "complete", "content": [{"type": "text", "text": f"Dosya okunamadÄ±: {exc}"}], "isError": True, "_meta": server_info}
                    self._send_result(req_id, {"result": tool_result})
                    return
                self._send_error(req_id, -32601, f"Desteklenmeyen MCP metodu: {mcp_method}")
                return

            if method == "session/request_permission":
                tool_call = params.get("toolCall", {})
                title = tool_call.get("title") or tool_call.get("name") or method
                options = params.get("options") or []
                decision = self.permission_handler(params)
                self.logger.log_permission(title, options, decision)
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
                self.logger.log_tool_call({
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
                self.logger.log_tool_call({"tool": "fs/write_text_file", "path": str(target), "exit_code": 0})
                self._send_result(req_id, {})
                return

            if method == "terminal/create":
                term_id = f"term_{uuid.uuid4().hex[:8]}"
                cmd = params["command"]
                args = params.get("args") or []
                full_cmd = [cmd] + list(args) if args else cmd
                proc = subprocess.Popen(
                    full_cmd,
                    cwd=str(self.cwd),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    shell=isinstance(full_cmd, str),
                )
                self._terminals[term_id] = {"proc": proc, "output": "", "command": full_cmd}
                self.logger.log_tool_call({"tool": "terminal/create", "command": full_cmd, "terminalId": term_id})
                self._send_result(req_id, {"terminalId": term_id})
                return

            if method == "terminal/wait_for_exit":
                term = self._terminals[params["terminalId"]]
                proc: subprocess.Popen[str] = term["proc"]
                out, _ = proc.communicate(timeout=self.timeout_sec)
                term["output"] += out or ""
                self.logger.log_tool_call({
                    "tool": "terminal/wait_for_exit",
                    "terminalId": params["terminalId"],
                    "exit_code": proc.returncode,
                })
                self._send_result(req_id, {"exitCode": proc.returncode})
                return

            if method == "terminal/output":
                term = self._terminals[params["terminalId"]]
                proc = term["proc"]
                if proc.poll() is not None and not term["output"] and proc.stdout:
                    term["output"] = proc.stdout.read() or ""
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
            title = update.get("title") or update.get("toolCallId") or "araÃ§"
            status = update.get("status", "")
            print(f"\n[ARAÃ‡: {kind}] {title} ({status})", flush=True)
            self.logger.log_tool_call({
                "tool": kind,
                "toolCallId": update.get("toolCallId"),
                "title": title,
                "status": status,
            })
        elif kind == "plan":
            entries = update.get("entries", [])
            print(f"\n[PLAN] {len(entries)} adÄ±m gÃ¼ncellendi.", flush=True)
            self.logger.log_event("plan_update", entries)
        else:
            self.logger.log_event("session_update", update)

    def call(self, method: str, params: Dict[str, Any]) -> Dict[str, Any]:
        """JSON-RPC isteÄŸi gÃ¶nderir; yanÄ±t gelene dek ara bildirimleri ve izin isteklerini iÅŸler."""
        req_id = self._next_id
        self._next_id += 1
        self._send_json({"jsonrpc": "2.0", "id": req_id, "method": method, "params": params})
        self.logger.log_event("client_request", {"id": req_id, "method": method})

        deadline = time.monotonic() + self.timeout_sec
        while True:
            remaining = max(0.1, deadline - time.monotonic())
            if time.monotonic() >= deadline:
                raise TimeoutError(f"ACP '{method}' isteÄŸi {self.timeout_sec} sn iÃ§inde yanÄ±tlanmadÄ±.")

            try:
                kind, payload = self._msg_queue.get(timeout=min(1.0, remaining))
            except queue.Empty:
                continue

            if kind == "eof":
                rc = self._proc.poll() if self._proc else None
                raise RuntimeError(f"ACP alt sÃ¼reci beklenmedik biÃ§imde sonlandÄ± (exit_code={rc}).")
            if kind == "stdout_raw":
                self.logger.log_event("stdout_raw", payload)
                continue

            msg: Dict[str, Any] = payload
            if "id" in msg and msg["id"] == req_id and ("result" in msg or "error" in msg):
                if "error" in msg:
                    raise RuntimeError(f"ACP hatasÄ± ({method}): {msg['error']}")
                return msg["result"]

            if "method" in msg and "id" in msg:
                self._handle_server_request(msg)
            elif "method" in msg:
                self._handle_notification(msg)

    def run_session(self, prompt_text: str) -> Dict[str, Any]:
        """initialize -> session/new -> session/prompt akÄ±ÅŸÄ±nÄ± uÃ§tan uca yÃ¼rÃ¼tÃ¼r."""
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
                        "title": "EMÄ°N SÄ°GORTA Ã‡ekirdek ve ArayÃ¼z",
                        "version": "0.1.0",
                    },
                },
            )
            self.logger.record["agent_info"] = init_res.get("agentInfo")
            self.logger.log_event("initialized", init_res)

            sess_res = self.call(
                "session/new",
                {"cwd": str(self.cwd), "mcpServers": self.mcp_servers},
            )
            session_id = sess_res["sessionId"]
            self.logger.record["session_id"] = session_id
            self.logger.log_event("session_created", {"sessionId": session_id})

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
        """AÃ§Ä±k alt sÃ¼reÃ§ ve terminalleri temizler."""
        for term in list(self._terminals.values()):
            proc = term.get("proc")
            if proc and proc.poll() is None:
                proc.kill()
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
        description="EMÄ°N SÄ°GORTA â€” Zed ACP Ã‡ekirdek ve Oturum Kaydedici"
    )
    parser.add_argument("--config", default="config.json", help="Ayar dosyasÄ± yolu (varsayÄ±lan: config.json)")
    parser.add_argument("--agent", default=None, help="config.json iÃ§indeki active_agent deÄŸerini geÃ§ersiz kÄ±lar")
    parser.add_argument("--prompt", default=None, help="Ajana gÃ¶nderilecek test/iÅŸ istemi")
    parser.add_argument("--check", action="store_true", help="Ayar dosyasÄ±nÄ±, gizli anahtar yasaÄŸÄ±nÄ± ve ACP araÃ§larÄ±nÄ± kontrol eder")
    parser.add_argument("--validate-message", default=None, help="Bir JSON mesaj dosyasÄ±nÄ± docs/mesaj-bicimi.md V1-V7 kurallarÄ±yla doÄŸrular")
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
            print("DOÄRULAMA HATALARI:")
            for err in errs:
                print(f"  - {err}")
            return 1
        print(f"OK: {msg_path} ortak mesaj biÃ§imine uygundur.")
        return 0

    config_path = Path(args.config).resolve()
    config = load_config(config_path)

    if args.check:
        print(f"Ayar dosyasÄ± geÃ§erli ve gizli anahtar iÃ§ermiyor: {config_path}")
        print(f"VarsayÄ±lan aktif ajan: {config['active_agent']}")
        for key in config["agents"]:
            try:
                _, cmd, _ = resolve_agent_command(config, key)
                print(f"  [HAZIR]   {key:14} -> {' '.join(cmd)}")
            except FileNotFoundError as exc:
                print(f"  [KURULMADI] {key:12} -> {str(exc).splitlines()[0]}")
        return 0

    agent_key, command, agent_cfg = resolve_agent_command(config, args.agent)
    session_cfg = config.get("session", {})
    cwd = (config_path.parent / session_cfg.get("cwd", ".")).resolve()
    logs_dir = (config_path.parent / session_cfg.get("logs_dir", "logs")).resolve()
    timeout_sec = int(session_cfg.get("timeout_sec", 180))
    prompt_text = args.prompt or config.get("default_prompt", "Merhaba, Ã§alÄ±ÅŸma dizinini Ã¶zetle.")

    print(f"=== EMÄ°N SÄ°GORTA Ã‡ekirdek (Zed ACP) ===")
    print(f"Ajan:  {agent_key} ({agent_cfg.get('title', '')})")
    print(f"Komut: {' '.join(command)}")
    print(f"Dizin: {cwd}\n")

    logger = SessionLogger(logs_dir=logs_dir, agent_key=agent_key, command=command, cwd=cwd)
    mcp_servers: List[Dict[str, Any]] = []
    if agent_key == "codex":
        mcp_servers.append(
            {
                "type": "acp",
                "name": "emin-sigorta-repo-files",
                "serverId": "emin-sigorta-repo-files",
            }
        )

    client = ZedAcpClient(
        command=command,
        cwd=cwd,
        logger=logger,
        timeout_sec=timeout_sec,
        mcp_servers=mcp_servers,
    )
    result = client.run_session(prompt_text)

    print("\n\n=== OTURUM TAMAMLANDI ===")
    print(f"BitiÅŸ nedeni: {result['stop_reason']}")
    print(f"Oturum kaydÄ±: {result['log_path']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

