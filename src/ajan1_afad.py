#!/usr/bin/env python3
"""Ajan 1 AFAD collector: browser-rendered public earthquake list only."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from ajan1_sources.afad import (
    MAX_LIVE_RECORDS,
    MIN_REQUEST_GAP_SECONDS,
    PAGE_URL,
    USER_AGENT,
    AfadSourceAdapter,
    check_robots,
    check_usage_guidance,
    extract_rows,
    normalize_location,
    normalize_province_key,
    numeric_value,
    parse_event_time,
)
from ajan1_task_result import serialize_task_result
from ajan1_validation import (
    OPTIONAL_RECORD_FIELDS,
    REQUIRED_RECORD_FIELDS,
    iso_utc,
    make_rejection_envelope,
    parse_utc_timestamp,
    utc_now,
    validate_fields,
    validate_task_result,
)
from ajan1_sources.base import AccessDecision, AccessStatus, SourceAccessError

DEFAULT_LIMIT = MAX_LIVE_RECORDS
DEFAULT_OUTPUT_DIR = Path("data/ajan1/afad")
DEFAULT_LOG_DIR = Path("logs/ajan1/afad")

LOG = logging.getLogger("ajan1_afad")


def make_logger(log_dir: Path) -> tuple[logging.Logger, Path]:
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / f"ajan1-afad-{utc_now().strftime('%Y%m%dT%H%M%SZ')}.log"
    logger = logging.getLogger("ajan1_afad")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()
    formatter = logging.Formatter("%(asctime)sZ %(levelname)s %(message)s")
    formatter.converter = time.gmtime
    file_handler = logging.FileHandler(log_path, encoding="utf-8")
    file_handler.setFormatter(formatter)
    stream_handler = logging.StreamHandler(sys.stderr)
    stream_handler.setFormatter(formatter)
    logger.addHandler(file_handler)
    logger.addHandler(stream_handler)
    return logger, log_path


async def collect(limit: int, output_dir: Path, log_dir: Path) -> Path:
    if not 1 <= limit <= MAX_LIVE_RECORDS:
        raise ValueError(f"İlk AFAD tarayıcı denemesi 1–{MAX_LIVE_RECORDS} kayıtla sınırlı.")
    adapter = AfadSourceAdapter()
    logger, log_path = make_logger(log_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    trace: list[dict[str, Any]] = []
    run_id = str(uuid.uuid4())
    task_id = str(uuid.uuid4())
    started = utc_now()
    source_fetched_at = iso_utc(started)
    out_path = output_dir / f"afad-run-{started.strftime('%Y%m%dT%H%M%SZ')}.json"
    records: list[dict[str, Any]] = []
    raw_records: list[dict[str, Any]] = []
    status = "failed"
    summary = "AFAD veri toplama başlatılamadı."
    access_status = "not_checked"
    failure_detail: str | None = None
    logger.info(
        "Ajan 1 çalışma başladı: run_id=%s started_at=%s source_url=%s limit=%d",
        run_id, iso_utc(started), PAGE_URL, limit,
    )

    async def record_step(tool: str, command: str, action: Any) -> Any:
        step_start = utc_now()
        code = 0
        try:
            return await action()
        except Exception:
            code = 1
            raise
        finally:
            trace.append({
                "tool": tool,
                "command": command,
                "started_at": iso_utc(step_start),
                "finished_at": iso_utc(),
                "exit_code": code,
            })

    try:
        # The policy check is a hard gate: no AFAD page navigation occurs unless
        # robots.txt is fetched as plain text and allows this exact page.
        robots_started = utc_now()
        decision = adapter.evaluate_access()
        access_status = decision.status.value
        robots_finished = utc_now()
        source_fetched_at = iso_utc(robots_finished)
        trace.append({
            "tool": "urllib.robotparser",
            "command": "GET AFAD robots.txt; validate last-earthquakes, map, and tutorial paths",
            "started_at": iso_utc(robots_started),
            "finished_at": iso_utc(robots_finished),
            "exit_code": 0 if decision.status is AccessStatus.ALLOWED else 1,
        })
        logger.info("AFAD erişim politikası (%s): %s", decision.status.value, decision.reason)
        if decision.status is not AccessStatus.ALLOWED:
            raise SourceAccessError(decision)

        # Do not treat tutorial-videos, or a generic HTTP response, as a terms
        # document. Until an official automated-use permission is verified,
        # stop before importing or launching Playwright.
        guidance = check_usage_guidance()
        if guidance["status"] != "allowed":
            policy_decision = AccessDecision(
                AccessStatus.UNKNOWN,
                guidance["guidance"],
                guidance["checked_at"],
            )
            access_status = policy_decision.status.value
            adapter.set_access_decision(policy_decision)
            trace.append({
                "tool": "policy-review",
                "command": "Check official AFAD automated-use terms; permission remains unverified",
                "started_at": guidance["checked_at"],
                "finished_at": iso_utc(),
                "exit_code": 1,
            })
            raise SourceAccessError(policy_decision)

        from playwright.async_api import async_playwright

        async with async_playwright() as playwright:
            browser = await record_step(
                "playwright", "chromium.launch(headless=True)",
                lambda: playwright.chromium.launch(headless=True),
            )
            try:
                context = await record_step(
                    "playwright", "browser.new_context(user_agent=..., locale='tr-TR')",
                    lambda: browser.new_context(user_agent=USER_AGENT, locale="tr-TR"),
                )
                page = await record_step("playwright", "context.new_page()", context.new_page)
                timeout_started = utc_now()
                page.set_default_timeout(30_000)
                trace.append({
                    "tool": "playwright",
                    "command": "page.set_default_timeout(30000)",
                    "started_at": iso_utc(timeout_started),
                    "finished_at": iso_utc(),
                    "exit_code": 0,
                })
                delay_start = utc_now()
                await record_step(
                    "playwright",
                    f"page.wait_for_timeout({MIN_REQUEST_GAP_SECONDS * 1000} ms) [polite request interval]",
                    lambda: page.wait_for_timeout(MIN_REQUEST_GAP_SECONDS * 1000),
                )
                trace[-1]["started_at"] = iso_utc(delay_start)

                response = await record_step(
                    "playwright",
                    f"page.goto({PAGE_URL!r}, wait_until='domcontentloaded')",
                    lambda: adapter.request_page(page, PAGE_URL, wait_until="domcontentloaded"),
                )
                if response is None or response.status >= 400:
                    raise RuntimeError(f"AFAD deprem sayfası HTTP hatası: {getattr(response, 'status', 'no response')}")
                rows = await record_step(
                    "playwright",
                    f"wait for rendered AFAD table and extract at most {limit} DOM rows (no API calls)",
                    lambda: adapter.collect_visible_rows(page, limit),
                )
                raw_html = await record_step(
                    "playwright", "page.content() after rendered table readiness [preserve AFAD HTML]", page.content
                )
                html_path = output_dir / f"afad-ham-{utc_now().strftime('%Y%m%dT%H%M%SZ')}.html"
                html_path.write_text(raw_html, encoding="utf-8")
                if not rows:
                    raise RuntimeError("AFAD sayfasında beklenen JavaScript yüklemeli deprem tablosu bulunamadı")

                fetched_at = iso_utc()
                source_fetched_at = fetched_at
                raw_records, records = adapter.normalize_records(rows[:limit], fetched_at)
                rejected = [item for item in raw_records if "rejection" in item]
                for item in rejected:
                    logger.warning("AFAD kaydı reddedildi: %s", json.dumps(item["rejection"], ensure_ascii=False))
                if records and rejected:
                    status = "partial"
                    summary = (
                        f"AFAD tablosundan {len(records)} kayıt doğrulandı; {len(rejected)} satır reddedildi. "
                        f"Red zarfları günlük dosyasına yazıldı: {log_path}."
                    )
                elif records:
                    status = "success"
                    summary = f"AFAD tablosundan {len(records)} kayıt doğrulandı. AFAD Deprem Dairesi kaynak gösterilmelidir."
                else:
                    status = "failed"
                    summary = (
                        f"AFAD tablosundaki {len(raw_records)} satırın hiçbiri doğrulamadan geçmedi. "
                        f"Red zarfları günlük dosyasına yazıldı: {log_path}."
                    )
                logger.info(summary)
            finally:
                await record_step("playwright", "browser.close()", browser.close)
    except Exception as exc:
        status = "partial" if records else "failed"
        detail = f"{type(exc).__name__}: {exc}"
        failure_detail = detail
        if records:
            summary = f"Toplama kısmen tamamlandı: {len(records)} doğrulanmış kayıt; sonraki adım başarısız: {detail}"
        else:
            summary = f"AFAD veri erişimi/toplama başarısız: {detail}"
        logger.exception("AFAD veri toplama başarısız")
        if not trace or trace[-1].get("exit_code") == 0:
            trace.append({
                "tool": "ajan1_afad",
                "command": "AFAD collector run",
                "started_at": iso_utc(started),
                "finished_at": iso_utc(),
                "exit_code": 1,
            })
    finally:
        finalize_started = utc_now()
        trace.append({
            "tool": "python",
            "command": "serialize task_result using the shared Ajan 1 contract",
            "started_at": iso_utc(finalize_started),
            "finished_at": iso_utc(),
            "exit_code": 0,
        })
        try:
            result = serialize_task_result(
                records=records,
                status=status,
                summary=summary,
                data_ref=str(out_path),
                source_url=PAGE_URL,
                fetched_at=source_fetched_at,
                tool_trace=trace,
                run_id=run_id,
                task_id=task_id,
                created_at=iso_utc(),
            )
        except Exception as exc:
            # Even an internal serialization fault must leave a schema-valid
            # failed task_result when the output directory is writable.
            trace[-1]["exit_code"] = 1
            status = "failed"
            records = []
            summary = f"task_result serileştirme hatası: {type(exc).__name__}: {exc}"
            trace.append({
                "tool": "python", "command": "task_result serialization validation",
                "started_at": iso_utc(), "finished_at": iso_utc(), "exit_code": 1,
            })
            result = serialize_task_result(
                records=records, status=status, summary=summary, data_ref=str(out_path),
                source_url=PAGE_URL, fetched_at=source_fetched_at, tool_trace=trace,
                run_id=run_id, task_id=task_id, created_at=iso_utc(),
            )
        out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        finished = utc_now()
        browser = "Chromium" if any(
            step.get("tool") == "playwright" and "chromium.launch" in step.get("command", "")
            for step in trace
        ) else "not_started"
        logger.info(
            "Ajan 1 çalışma tamamlandı: started_at=%s finished_at=%s source_url=%s "
            "access_decision=%s browser=%s tool_steps=%d record_count=%d status=%s error=%s task_result=%s",
            iso_utc(started), iso_utc(finished), PAGE_URL, access_status, browser,
            len(trace), len(records), status, failure_detail or "none", out_path,
        )
    return out_path

def self_test() -> dict[str, Any]:
    now = utc_now().replace(microsecond=0)
    now_iso = iso_utc(now)
    event_time = iso_utc(now - timedelta(minutes=5))
    assert normalize_province_key("Kahramanmaraş") == "KAHRAMANMARAS"
    assert normalize_location("Pazarcık (Kahramanmaraş)")[:2] == ("Kahramanmaraş", "Pazarcık")
    assert normalize_location("Ege Denizi - [08.40 km] Seferihisar (İzmir)")[:2] == (None, None)
    assert parse_event_time((now - timedelta(minutes=5) + timedelta(hours=3)).strftime("%Y-%m-%d %H:%M:%S")) == event_time

    synthetic_record = {
        "kayit_id": "TEST-EQ-001",
        "tarih_saat": event_time,
        "olay_zamani": event_time,
        "enlem": 0.1234,
        "boylam": 0.5678,
        "derinlik_km": 1.2,
        "buyukluk": 1.0,
        "il": "TEST İLİ",
        "ilce": "TEST İLÇESİ",
        "il_anahtari": "TESTILI",
        "konum": "SENTETİK TEST KONUMU",
        "yer": "SENTETİK TEST KONUMU",
        "eksik_alanlar": [],
        "kaynak": "afad",
        "uretim_zamani": now_iso,
        "buyukluk_turu": "ML",
    }
    trace = [{
        "tool": "self-test",
        "command": "Create and validate a synthetic Ajan 1 task_result; no network access",
        "started_at": now_iso,
        "finished_at": now_iso,
        "exit_code": 0,
    }]
    fixture_result = serialize_task_result(
        records=[synthetic_record],
        status="success",
        summary="SENTETİK TEST VERİSİ — gerçek deprem verisi değildir.",
        data_ref="data/ornek-ajan1.json",
        source_url="data/ornek-ajan1.json",
        fetched_at=now_iso,
        tool_trace=trace,
        created_at=now_iso,
    )
    round_trip = json.loads(json.dumps(fixture_result, ensure_ascii=False, allow_nan=False))
    assert round_trip["payload"]["output"]["kayit_sayisi"] == len(round_trip["payload"]["output"]["kayitlar"]) == 1
    assert not validate_task_result(round_trip, now)
    for identifier in (
        round_trip["envelope"]["msg_id"],
        round_trip["envelope"]["run_id"],
        round_trip["payload"]["task_id"],
    ):
        assert uuid.UUID(identifier).version == 4
    assert round_trip["payload"]["output"]["kayitlar"][0]["kaynak"] == "afad"
    assert round_trip["payload"]["output"]["kayitlar"][0]["uretim_zamani"].endswith("Z")
    assert round_trip["payload"]["source_ref"]["url"] and round_trip["payload"]["source_ref"]["fetched_at"]
    assert round_trip["payload"]["tool_trace"]

    malformed = dict(synthetic_record)
    malformed["enlem"] = 91
    assert any("enlem" in issue for issue in validate_fields(malformed, now))
    invalid_row = {
        "event_id": "999001",
        "event_time": (now - timedelta(minutes=5) + timedelta(hours=3)).strftime("%Y-%m-%d %H:%M:%S"),
        "latitude": "91",
        "longitude": "29.0",
        "depth_km": "5.0",
        "magnitude": "2.0",
        "magnitude_type": "ML",
        "place": "Test İlçe (Test İli)",
    }
    rejected_rows, valid_rows = extract_rows([invalid_row], now_iso)
    assert not valid_rows and rejected_rows[0]["rejection"]["durum"] == "red"
    assert rejected_rows[0]["rejection"]["hedef_ajan"] == "ajan1"
    assert "kayitlar[0].enlem" in rejected_rows[0]["rejection"]["sorunlu_alanlar"]

    failure_result = serialize_task_result(
        records=[],
        status="failed",
        summary="AFAD veri erişimi/toplama başarısız: PermissionError: robots.txt erişim izni doğrulanamadı.",
        data_ref="data/ajan1/afad/afad-run-failed.json",
        source_url=PAGE_URL,
        fetched_at=now_iso,
        tool_trace=[{**trace[0], "exit_code": 1}],
        created_at=now_iso,
    )
    assert not validate_task_result(failure_result, now)
    assert failure_result["payload"]["status"] == "failed"
    assert failure_result["payload"]["output"]["kayit_sayisi"] == 0
    assert failure_result["payload"]["source_ref"]["fetched_at"].endswith("Z")

    print("Self-test başarılı: sözleşme serileştirmesi, sentetik kayıt, reddetme ve başarısız task_result doğrulandı.")
    print("SENTETİK_TASK_RESULT_JSON=")
    print(json.dumps(round_trip, ensure_ascii=False, indent=2, allow_nan=False))
    return round_trip

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Ajan 1 — AFAD Son Depremler sayfası Playwright toplayıcısı")
    parser.add_argument("--limit", type=int, default=DEFAULT_LIMIT, help=f"İlk canlı denemede işlenecek görünür satır (1–{MAX_LIVE_RECORDS})")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--log-dir", type=Path, default=DEFAULT_LOG_DIR)
    parser.add_argument("--self-test", action="store_true", help="Ağ erişimi olmadan yerel dönüştürme/doğrulama kontrolleri")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.self_test:
        self_test()
        return 0
    if not 1 <= args.limit <= MAX_LIVE_RECORDS:
        print(f"--limit 1 ile {MAX_LIVE_RECORDS} arasında olmalıdır.", file=sys.stderr)
        return 2
    result_path = asyncio.run(collect(args.limit, args.output_dir, args.log_dir))
    print(result_path)
    result = json.loads(result_path.read_text(encoding="utf-8"))
    status = result["payload"]["status"]
    return 0 if status in {"success", "partial"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
