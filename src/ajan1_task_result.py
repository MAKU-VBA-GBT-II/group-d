"""Common Ajan 1 task_result construction."""

from __future__ import annotations

import uuid
from typing import Any

from ajan1_validation import iso_utc, validate_task_result


def serialize_task_result(
    records: list[dict[str, Any]],
    status: str,
    summary: str,
    data_ref: str,
    source_url: str,
    fetched_at: str,
    tool_trace: list[dict[str, Any]],
    *,
    run_id: str | None = None,
    task_id: str | None = None,
    created_at: str | None = None,
) -> dict[str, Any]:
    result = {
        "envelope": {
            "msg_id": str(uuid.uuid4()),
            "created_at": created_at or iso_utc(),
            "source_agent": "ajan1",
            "target_agent": "cekirdek",
            "run_id": run_id or str(uuid.uuid4()),
            "seq": 1,
            "msg_type": "task_result",
            "schema_version": "1.0",
        },
        "payload": {
            "task_id": task_id or str(uuid.uuid4()),
            "status": status,
            "output": {
                "kayit_sayisi": len(records),
                "data_ref": data_ref,
                "summary": summary,
                "kayitlar": records,
            },
            "tool_trace": tool_trace,
            "source_ref": {"url": source_url, "fetched_at": fetched_at},
        },
    }
    problems = validate_task_result(result)
    if problems:
        raise ValueError("task_result sözleşme doğrulaması başarısız: " + "; ".join(problems))
    return result
