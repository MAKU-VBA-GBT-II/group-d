#!/usr/bin/env python3
"""
`tests/test_acp_zincir.py` için deterministik 3 ajanlı Zed ACP test sunucusu.

`session/prompt` içindeki ajanın rolüne ve komutlara göre gerçek `src/ajan1_toplayici.py`,
`src/ajan2_analiz.py` veya `src/ajan3_denetim.py` betiklerini alt süreçte çağırır ve
`session/request_permission` izin akışını test eder.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path


def send(payload: dict) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def read_msg() -> dict:
    line = sys.stdin.readline()
    if not line:
        raise EOFError("stdin kapandı")
    return json.loads(line)


def _extract_cmd(prompt_text: str) -> str:
    m = re.search(r"`(python\s+src/[^`]+)`", prompt_text)
    if not m:
        raise ValueError(f"Komut bulunamadı: {prompt_text}")
    return m.group(1)


def main() -> int:
    cwd = Path.cwd()
    step_counter = 0

    for line in sys.stdin:
        stripped = line.strip()
        if not stripped:
            continue
        msg = json.loads(stripped)
        req_id = msg.get("id")
        method = msg.get("method")
        params = msg.get("params") or {}

        if method == "initialize":
            send({
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": params.get("protocolVersion", 1),
                    "agentCapabilities": {"promptCapabilities": {"embeddedContext": True}},
                    "agentInfo": {"name": "mock-chain-acp", "title": "Mock Chain ACP", "version": "1.0.0"},
                },
            })
        elif method == "session/new":
            # ACP sunucusu bu çalışma dizininde başlatıldığından testi kendi CWD'sinde tut.
            cwd = Path.cwd()
            send({"jsonrpc": "2.0", "id": req_id, "result": {"sessionId": f"sess-chain-{step_counter}"}})
        elif method == "session/prompt":
            step_counter += 1
            session_id = params["sessionId"]
            prompt_text = params["prompt"][0]["text"]
            cmd_line = _extract_cmd(prompt_text)

            # Ajan 1 red sonrası mock veri veya normal mock veri yazımı
            send({
                "jsonrpc": "2.0",
                "id": 8000 + step_counter,
                "method": "session/request_permission",
                "params": {
                    "sessionId": session_id,
                    "toolCall": {
                        "toolCallId": f"tc-{step_counter}",
                        "title": f"Komut çalıştır: {cmd_line}",
                        "kind": "execute",
                        "rawInput": {"command": cmd_line},
                    },
                    "options": [
                        {"optionId": "allow_once", "name": "İzin ver", "kind": "allow_once"},
                        {"optionId": "reject_once", "name": "Reddet", "kind": "reject_once"},
                    ],
                },
            })
            perm_resp = read_msg()
            outcome = perm_resp.get("result", {}).get("outcome", {})
            if outcome.get("outcome") != "selected" or not str(outcome.get("optionId", "")).startswith("allow"):
                send({
                    "jsonrpc": "2.0",
                    "method": "session/update",
                    "params": {
                        "sessionId": session_id,
                        "update": {
                            "sessionUpdate": "agent_message_chunk",
                            "content": {"type": "text", "text": "ACP araç izni kullanıcı tarafından reddedildi."},
                        },
                    },
                })
                send({"jsonrpc": "2.0", "id": req_id, "result": {"stopReason": "end_turn"}})
                continue

            parts = cmd_line.split()
            parts[0] = sys.executable

            # Ajan 1 çağrısı ise ağsız deterministik taze çıktı yaz
            if "ajan1_toplayici.py" in cmd_line:
                out_idx = parts.index("--output") + 1
                out_path = cwd / parts[out_idx]
                run_id = parts[parts.index("--run-id") + 1]
                seq = int(parts[parts.index("--seq") + 1])

                # Gerçek ajan1_toplayici --self-test çalıştır ve güncel saatle yaz
                res = subprocess.run([sys.executable, "src/ajan1_toplayici.py", "--self-test"], cwd=cwd, capture_output=True, text=True)
                data = json.loads(res.stdout)
                data["envelope"]["run_id"] = run_id
                data["envelope"]["seq"] = seq
                # Malatya kaydının poliçelerle eşleşmesi garanti
                out_path.parent.mkdir(parents=True, exist_ok=True)
                out_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
                rc = 0
            else:
                if "Ajan 3 red regresyonu" in prompt_text and "--decision" in parts and "tur_0_ajan3_karar.json" in parts[parts.index("--decision") + 1]:
                    analiz = cwd / parts[parts.index("--input") + 1]
                    veri = json.loads(analiz.read_text(encoding="utf-8"))
                    kayit = veri["payload"]["output"]["bolge_riskleri"][0]
                    kayit.update(kaynak="BILINMEYEN", prim_katsayisi=9)
                    analiz.write_text(json.dumps(veri), encoding="utf-8")
                proc = subprocess.run(parts, cwd=cwd, capture_output=True, text=True)
                rc = proc.returncode

            send({
                "jsonrpc": "2.0",
                "method": "session/update",
                "params": {
                    "sessionId": session_id,
                    "update": {
                        "sessionUpdate": "tool_call",
                        "toolCallId": f"tc-exec-{step_counter}",
                        "title": cmd_line,
                        "status": "completed" if rc == 0 else "failed",
                    },
                },
            })
            send({
                "jsonrpc": "2.0",
                "method": "session/update",
                "params": {
                    "sessionId": session_id,
                    "update": {
                        "sessionUpdate": "agent_message_chunk",
                        "content": {"type": "text", "text": f"Adım tamamlandı (exit_code={rc})."},
                    },
                },
            })
            send({"jsonrpc": "2.0", "id": req_id, "result": {"stopReason": "end_turn"}})
        else:
            send({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": "Unknown method"}})
    return 0


if __name__ == "__main__":
    sys.exit(main())
