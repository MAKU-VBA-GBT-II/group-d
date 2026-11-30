#!/usr/bin/env python3
"""
Yalnızca otomatik birim testleri (`tests/test_acp_cekirdek.py`) için kullanılan
deterministik Zed ACP JSON-RPC 2.0 protokol test ajanı.
"""

import json
import sys


def send(payload: dict) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def read_msg() -> dict:
    line = sys.stdin.readline()
    if not line:
        raise EOFError("stdin kapandı")
    return json.loads(line)


def main() -> int:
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
                    "agentInfo": {"name": "test-acp-agent", "title": "Test ACP Agent", "version": "1.0.0"},
                },
            })
        elif method == "session/new":
            send({
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"sessionId": "sess-test-001"},
            })
        elif method == "session/prompt":
            session_id = params["sessionId"]

            # 1. Araç çağrısı bildirimi gönder
            send({
                "jsonrpc": "2.0",
                "method": "session/update",
                "params": {
                    "sessionId": session_id,
                    "update": {
                        "sessionUpdate": "tool_call",
                        "toolCallId": "tc-1",
                        "title": "config.json dosyasını oku",
                        "status": "in_progress",
                    },
                },
            })

            # 2. İzin isteği gönder ve yanıt bekle
            send({
                "jsonrpc": "2.0",
                "id": 9001,
                "method": "session/request_permission",
                "params": {
                    "sessionId": session_id,
                    "toolCall": {
                        "toolCallId": "tc-1",
                        "title": "config.json dosyasını oku",
                        "kind": "read",
                    },
                    "options": [
                        {"optionId": "allow_once", "name": "Bir kez izin ver", "kind": "allow_once"},
                        {"optionId": "reject_once", "name": "Reddet", "kind": "reject_once"},
                    ],
                },
            })
            perm_resp = read_msg()
            outcome = perm_resp.get("result", {}).get("outcome", {})

            if outcome.get("outcome") == "selected" and outcome.get("optionId") == "allow_once":
                # 3. İzin onaylandıysa fs/read_text_file çağrısı yap
                send({
                    "jsonrpc": "2.0",
                    "id": 9002,
                    "method": "fs/read_text_file",
                    "params": {"sessionId": session_id, "path": "config.json"},
                })
                fs_resp = read_msg()
                content = fs_resp.get("result", {}).get("content", "")
                reply_text = f"İzin onaylandı; config.json okundu ({len(content)} karakter)."
            else:
                reply_text = "İzin kullanıcı tarafından reddedildi veya iptal edildi."

            # 4. Canlı çıktı parçası gönder
            send({
                "jsonrpc": "2.0",
                "method": "session/update",
                "params": {
                    "sessionId": session_id,
                    "update": {
                        "sessionUpdate": "agent_message_chunk",
                        "content": {"type": "text", "text": reply_text},
                    },
                },
            })

            # 5. session/prompt sonucunu kapat
            send({
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"stopReason": "end_turn"},
            })
        else:
            send({
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": f"Unknown method: {method}"},
            })
    return 0


if __name__ == "__main__":
    sys.exit(main())
