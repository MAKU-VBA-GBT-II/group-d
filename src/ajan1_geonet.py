"""One-shot GeoNet live browser run; no direct API calls are made here."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from playwright.async_api import async_playwright

from ajan1_sources.base import AccessStatus
from ajan1_sources.geonet import (
    ATTRIBUTION,
    BLOCKED_ORIGIN,
    LICENSE_NAME,
    LICENSE_URL,
    MAX_LIVE_RECORDS,
    PAGE_URL,
    GeoNetSourceAdapter,
)
from ajan1_task_result import serialize_task_result


REPO_ROOT = Path(__file__).resolve().parents[1]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _trace(tool: str, command: str, started: str, exit_code: int, finished: str | None = None) -> dict[str, Any]:
    return {
        "tool": tool,
        "command": command,
        "started_at": started,
        "finished_at": finished or _now(),
        "exit_code": exit_code,
    }


async def run_live(root: Path = REPO_ROOT, limit: int = MAX_LIVE_RECORDS) -> dict[str, Any]:
    if not 1 <= limit <= MAX_LIVE_RECORDS:
        raise ValueError(f"Canlı tarayıcı denemesi 1–{MAX_LIVE_RECORDS} kayıtla sınırlı.")
    root = root.resolve()
    data_dir = root / "data" / "ajan1" / "geonet"
    log_dir = root / "logs" / "ajan1" / "geonet"
    data_dir.mkdir(parents=True, exist_ok=True)
    log_dir.mkdir(parents=True, exist_ok=True)

    run_start = _now()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    raw_path = data_dir / f"geonet-raw-{stamp}.json"
    result_path = data_dir / f"geonet-task-result-{stamp}.json"
    log_path = log_dir / f"geonet-run-{stamp}.log"
    adapter = GeoNetSourceAdapter()
    trace: list[dict[str, Any]] = []
    raw_html = ""
    raw_rows: list[dict[str, Any]] = []
    browser_name = "Chromium (Playwright)"
    browser_version = "unknown"
    blocked_requests: list[str] = []
    final_url = PAGE_URL
    page_status: int | None = None
    fetched_at = run_start
    failure: str | None = None

    access_start = _now()
    decision = adapter.evaluate_access()
    trace.append(_trace("python-urllib", "GeoNet robots.txt: www.geonet.org.nz ve api.geonet.org.nz; no redirects", access_start, 0 if decision.status is AccessStatus.ALLOWED else 1))

    if decision.status is AccessStatus.ALLOWED:
        browser_start = _now()
        try:
            async with async_playwright() as playwright:
                browser = await playwright.chromium.launch(headless=True)
                browser_version = browser.version
                context = await browser.new_context(locale="en-NZ", timezone_id="Pacific/Auckland")

                async def guard(route: Any) -> None:
                    host = (urlparse(route.request.url).hostname or "").lower()
                    if host == BLOCKED_ORIGIN:
                        blocked_requests.append(route.request.url)
                        await route.abort()
                    elif route.request.is_navigation_request() and (
                        host != "www.geonet.org.nz"
                        or urlparse(route.request.url).path != "/earthquake/weak"
                    ):
                        blocked_requests.append(route.request.url)
                        await route.abort()
                    else:
                        await route.continue_()

                await context.route("**/*", guard)
                page = await context.new_page()
                response = await adapter.request_page(page, wait_until="domcontentloaded", timeout=90_000)
                page_status = response.status if response else None
                final_url = page.url
                if (urlparse(final_url).hostname or "").lower() != "www.geonet.org.nz":
                    raise RuntimeError(f"Resmî GeoNet alan adı dışına yönlendirildi: {urlparse(final_url).hostname}")
                await page.wait_for_selector(".card-quake", state="visible", timeout=30_000)
                sorted_recent = await adapter.set_recent_sort(page)
                if not sorted_recent:
                    raise RuntimeError("Görünür Recent first sıralama kontrolü bulunamadı.")
                await page.wait_for_timeout(1_000)
                raw_rows = await adapter.collect_visible_rows(page, limit)
                if not raw_rows:
                    raise RuntimeError("GeoNet JavaScript DOM'unda okunabilir deprem kartı bulunamadı.")
                raw_html = await page.content()
                fetched_at = _now()
                await browser.close()
            trace.extend([
                _trace("playwright", f"chromium.launch(headless=True); goto({PAGE_URL})", browser_start, 0),
                _trace("playwright", "DOM sort Recent first; extract visible .card-quake cards (max 10)", browser_start, 0),
            ])
        except Exception as exc:
            failure = f"{type(exc).__name__}: {exc}"
            trace.append(_trace("playwright", f"GeoNet browser collection: {failure}", browser_start, 1))
    else:
        failure = f"GeoNet robots/access gate {decision.status.value}: {decision.reason}"

    accepted, rejected = adapter.normalize_records(raw_rows, fetched_at)
    if raw_rows and rejected:
        failure = (
            f"Tarayıcıdan gerçek GeoNet gözlemleri alındı; {len(rejected)} kayıt zorunlu kaynak alanları "
            "eksik veya geçersiz olduğu için reddedildi. Eksik değerler uydurulmadı."
        )

    raw_document = {
        "evidence_type": "real_browser_dom_observations",
        "synthetic": False,
        "source": {"url": PAGE_URL, "final_url": final_url, "fetched_at": fetched_at},
        "access_decision": {"status": decision.status.value, "reason": decision.reason, "evidence": adapter.policy_evidence},
        "license": {"name": LICENSE_NAME, "url": LICENSE_URL, "attribution": ATTRIBUTION, "endorsement_claim": False},
        "changes_made": ["GeoNet DOM alan adları ham gözlem alanlarına eşlendi.", "DOM'daki Unix epoch saniyesi UTC ISO 8601 Z zamanına çevrildi."],
        "browser": {"name": browser_name, "version": browser_version},
        "ui_action": "Recent first sıralaması görünür select kontrolünden uygulandı.",
        "blocked_hosts": sorted({urlparse(url).hostname or "" for url in blocked_requests}),
        "observations": raw_rows,
        "raw_html": raw_html,
        "normalization": {"accepted": len(accepted), "rejected": rejected},
        "note": "GeoNet verisi Yeni Zelanda kapsamındadır. GeoNet/Earth Sciences New Zealand bu projeyi desteklediği veya onayladığı iddiası yoktur.",
    }
    raw_path.write_text(json.dumps(raw_document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if not accepted:
        task_status = "failed"
    elif rejected or any(record["eksik_alanlar"] for record in accepted):
        task_status = "partial"
    else:
        task_status = "success"
    summary = (
        f"GeoNet CC BY 3.0 NZ ({LICENSE_URL}); attribution: {ATTRIBUTION}. "
        f"Erişim kararı: {decision.status.value}. Gerçek tarayıcı DOM gözlemi: {len(raw_rows)}; "
        f"ortak şemaya uygun kayıt: {len(accepted)}. Kaynakta bulunmayan isteğe bağlı değerler null ve "
        "eksik alan listesinde tutuldu; koordinat/il/ilçe uydurulmadı. Dönüşüm: DOM zamanı UTC ISO 8601'e çevrildi. "
        "GeoNet/Earth Sciences New Zealand bu projeyi desteklediği veya onayladığı iddia edilmez."
    )
    if failure:
        summary += f" Durum başarısız: {failure}"

    trace.append(_trace("ajan1-validation", f"GeoNet normalize: raw={len(raw_rows)}, accepted={len(accepted)}, rejected={len(rejected)}", run_start, 0 if not raw_rows or rejected else 1))
    result = serialize_task_result(
        accepted,
        task_status,
        summary,
        raw_path.relative_to(root).as_posix(),
        PAGE_URL,
        fetched_at,
        trace,
    )
    result_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    run_end = _now()
    log_lines = [
        "Ajan 1 GeoNet canlı tarayıcı çalıştırma kaydı",
        f"started_at={run_start}",
        f"finished_at={run_end}",
        f"source_url={PAGE_URL}",
        f"final_url={final_url}",
        f"license={LICENSE_NAME} {LICENSE_URL}",
        f"attribution={ATTRIBUTION}",
        f"access_decision={decision.status.value}",
        f"access_reason={decision.reason}",
        f"browser={browser_name} {browser_version}",
        "ui_action=Recent first sort control",
        f"http_status={page_status}",
        f"real_dom_records={len(raw_rows)}",
        f"validated_records={len(accepted)}",
        f"rejected_records={len(rejected)}",
        f"missing_optional_fields={','.join(sorted({field for record in accepted for field in record['eksik_alanlar']}))}",
        f"blocked_robots_denied_requests={len(blocked_requests)}",
        f"task_result_status={task_status}",
        f"raw_output={raw_path.relative_to(root).as_posix()}",
        f"task_result={result_path.relative_to(root).as_posix()}",
        f"error={failure or ''}",
        "endorsement_claim=false",
    ]
    log_path.write_text("\n".join(log_lines) + "\n", encoding="utf-8")
    return {"result": result, "raw_path": raw_path, "result_path": result_path, "log_path": log_path, "raw_count": len(raw_rows), "accepted_count": len(accepted), "rejected_count": len(rejected), "access": decision.status.value, "failure": failure}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="one live, policy-gated Playwright run (maximum 10 records)")
    parser.add_argument("--limit", type=int, default=MAX_LIVE_RECORDS)
    args = parser.parse_args()
    if not args.live:
        parser.error("Live GeoNet run requires explicit --live.")
    outcome = asyncio.run(run_live(limit=args.limit))
    print(json.dumps({
        "access": outcome["access"],
        "raw_count": outcome["raw_count"],
        "accepted_count": outcome["accepted_count"],
        "rejected_count": outcome["rejected_count"],
        "raw_output": outcome["raw_path"].as_posix(),
        "task_result": outcome["result_path"].as_posix(),
        "log": outcome["log_path"].as_posix(),
        "task_status": outcome["result"]["payload"]["status"],
    }, ensure_ascii=False))
    return 0 if outcome["result"]["payload"]["status"] in {"success", "partial"} else 2


if __name__ == "__main__":
    sys.exit(main())
