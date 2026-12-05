#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Ajan 1 — Web Veri Toplayıcı (AFAD Playwright + Kandilli HTTP GET + MGM Durum Kontrolü)
Yazar: Mehmet Emin EMEK (Ajan 1)
Şirket: EMİN SİGORTA (Grup D)
Ders: VBA II / Güncel Bilişim Teknolojileri II — Duyuru 10 & Duyuru 11

Kurallar:
- Yalnızca docs/oneri.md'de tanımlı kamuya açık afet kaynakları kullanılır.
- Giriş (login), captcha veya kişisel veri toplanmaz.
- İstekler arasında bekleme (rate limiting) uygulanır.
- Kaynakta bulunmayan il/ilçe tahmin edilmez veya uydurulmaz.
- Çıktılar docs/mesaj-bicimi.md (v1.1), src/acp_cekirdek.py ve src/ajan2_analiz.py ile tam uyumludur.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

import requests

_SRC_DIR = Path(__file__).resolve().parent
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from ajan1_sources.base import AccessDecision, AccessStatus, evaluate_robots  # noqa: E402

USER_AGENT = "EminSigorta-Ajan1/1.1 (Academic; MAKU VBA-II)"
AFAD_URL = "https://deprem.afad.gov.tr/last-earthquakes.html"
KANDILLI_URL = "http://www.koeri.boun.edu.tr/scripts/lst0.asp"
MGM_ROBOTS_URL = "https://www.mgm.gov.tr/robots.txt"
MGM_UYARI_URL = "https://www.mgm.gov.tr/Meteouyari/turkiye.aspx"

TRT_OFFSET = timezone(timedelta(hours=3))

TURKEY_PROVINCES = {
    "ADANA", "ADIYAMAN", "AFYONKARAHISAR", "AGRI", "AKSARAY", "AMASYA", "ANKARA", "ANTALYA",
    "ARDAHAN", "ARTVIN", "AYDIN", "BALIKESIR", "BARTIN", "BATMAN", "BAYBURT", "BILECIK",
    "BINGOL", "BITLIS", "BOLU", "BURDUR", "BURSA", "CANAKKALE", "CANKIRI", "CORUM",
    "DENIZLI", "DIYARBAKIR", "DUZCE", "EDIRNE", "ELAZIG", "ERZINCAN", "ERZURUM", "ESKISEHIR",
    "GAZIANTEP", "GIRESUN", "GUMUSHANE", "HAKKARI", "HATAY", "IGDIR", "ISPARTA", "ISTANBUL",
    "IZMIR", "KAHRAMANMARAS", "KARABUK", "KARAMAN", "KARS", "KASTAMONU", "KAYSERI", "KILIS",
    "KIRIKKALE", "KIRKLARELI", "KIRSEHIR", "KOCAELI", "KONYA", "KUTAHYA", "MALATYA", "MANISA",
    "MARDIN", "MERSIN", "MUGLA", "MUS", "NEVSEHIR", "NIGDE", "ORDU", "OSMANIYE", "RIZE",
    "SAKARYA", "SAMSUN", "SANLIURFA", "SIIRT", "SINOP", "SIVAS", "SIRNAK", "TEKIRDAG",
    "TOKAT", "TRABZON", "TUNCELI", "USAK", "VAN", "YALOVA", "YOZGAT", "ZONGULDAK",
}

KANDILLI_LINE_RE = re.compile(
    r"^(\d{4}\.\d{2}\.\d{2})\s+(\d{2}:\d{2}:\d{2})\s+"
    r"([\d.-]+)\s+([\d.-]+)\s+([\d.-]+)\s+"
    r"(\S+)\s+(\S+)\s+(\S+)\s+(.+?)\s+(İlksel|REVIZE\d*.*)$"
)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def normalize_il_anahtari(il_adi: str) -> str:
    """docs/veri-sozlugu.md ve src/ajan2_analiz.py ile birebir aynı il normalizasyonu."""
    tr_map = str.maketrans("İIıiğĞüÜşŞöÖçÇ", "IIIIgguussoocc")
    return il_adi.translate(tr_map).strip().upper().replace(" ", "_").replace("-", "_")


def parse_turkey_location(yer: str) -> tuple[str, str, str] | None:
    """
    'İlçe (İl)' veya Kandilli 'KÖY-İLÇE (İL)' biçimindeki yer metninden
    yalnızca açıkça Türkiye'nin 81 ilinden biri yazılıysa (il, ilce, il_anahtari) döner.
    Deniz/yurt dışı kayıtlarda tahmin veya uydurma yapmaz; None döner.
    """
    if not isinstance(yer, str):
        return None
    m = re.match(r"^(.*?)\s*\(([^()]+)\)\s*$", yer.strip())
    if not m:
        return None
    sol, il_raw = m.group(1).strip(), m.group(2).strip()
    il_key = normalize_il_anahtari(il_raw)
    if il_key not in TURKEY_PROVINCES:
        return None
    ilce = sol.split("-")[-1].strip() if "-" in sol else sol
    if not ilce:
        return None
    return il_raw, ilce, il_key


def parse_afad_rows(raw_rows: list[dict[str, Any]], produced_at: str, max_records: int = 20) -> list[dict[str, Any]]:
    """AFAD JS tablosundan okunan ham satırları sözleşme kayıtlarına dönüştürür."""
    records: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for idx, item in enumerate(raw_rows):
        cells = item.get("cells") or []
        if len(cells) < 7:
            continue
        tarih_ts, enlem_s, boylam_s, derinlik_s, tip, mag_s, yer = cells[:7]
        loc = parse_turkey_location(yer)
        if not loc:
            continue
        il, ilce, il_key = loc
        try:
            dt_trt = datetime.strptime(tarih_ts.strip(), "%Y-%m-%d %H:%M:%S").replace(tzinfo=TRT_OFFSET)
            enlem = float(enlem_s)
            boylam = float(boylam_s)
            derinlik = float(derinlik_s)
            buyukluk = float(mag_s)
        except ValueError:
            continue

        dt_utc = dt_trt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        href = str(item.get("href") or "")
        m_id = re.search(r"(\d{4,})", href)
        rec_id = f"AFAD-{m_id.group(1)}" if m_id else f"AFAD-{dt_trt.strftime('%Y%m%d%H%M%S')}-{idx + 1:02d}"
        if rec_id in seen_ids:
            continue
        seen_ids.add(rec_id)

        records.append({
            "kayit_id": rec_id,
            "olay_zamani": dt_utc,
            "tarih_saat": dt_utc,
            "enlem": enlem,
            "boylam": boylam,
            "derinlik_km": derinlik,
            "buyukluk": buyukluk,
            "buyukluk_turu": (tip or "ML").strip(),
            "il": il,
            "ilce": ilce,
            "il_anahtari": il_key,
            "konum": yer.strip(),
            "yer": yer.strip(),
            "kaynak": "afad",
            "uretim_zamani": produced_at,
            "eksik_alanlar": [],
        })
        if len(records) >= max_records:
            break
    return records


def parse_kandilli_text(bulletin_text: str, produced_at: str, max_records: int = 20) -> list[dict[str, Any]]:
    """Kandilli Rasathanesi lst0.asp metin bültenini sözleşme kayıtlarına dönüştürür."""
    records: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for idx, line in enumerate(bulletin_text.splitlines()):
        m = KANDILLI_LINE_RE.match(line.strip())
        if not m:
            continue
        date_s, time_s, lat_s, lon_s, dep_s, md_s, ml_s, mw_s, yer, _ = m.groups()
        loc = parse_turkey_location(yer)
        if not loc:
            continue
        il, ilce, il_key = loc

        mag_val = None
        mag_type = "ML"
        for m_t, val_s in (("ML", ml_s), ("Mw", mw_s), ("MD", md_s)):
            if val_s != "-.-":
                try:
                    mag_val = float(val_s)
                    mag_type = m_t
                    break
                except ValueError:
                    continue
        if mag_val is None:
            continue

        try:
            dt_trt = datetime.strptime(f"{date_s} {time_s}", "%Y.%m.%d %H:%M:%S").replace(tzinfo=TRT_OFFSET)
            enlem = float(lat_s)
            boylam = float(lon_s)
            derinlik = float(dep_s)
        except ValueError:
            continue

        dt_utc = dt_trt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        rec_id = f"KOERI-{dt_trt.strftime('%Y%m%d%H%M%S')}-{idx + 1:03d}"
        if rec_id in seen_ids:
            continue
        seen_ids.add(rec_id)

        records.append({
            "kayit_id": rec_id,
            "olay_zamani": dt_utc,
            "tarih_saat": dt_utc,
            "enlem": enlem,
            "boylam": boylam,
            "derinlik_km": derinlik,
            "buyukluk": mag_val,
            "buyukluk_turu": mag_type,
            "il": il,
            "ilce": ilce,
            "il_anahtari": il_key,
            "konum": yer.strip(),
            "yer": yer.strip(),
            "kaynak": "kandilli",
            "uretim_zamani": produced_at,
            "eksik_alanlar": [],
        })
        if len(records) >= max_records:
            break
    return records


def build_task_result(
    *,
    records: list[dict[str, Any]],
    source_url: str,
    fetched_at: str,
    data_ref: str,
    summary: str,
    tool_trace: list[dict[str, Any]],
    status: str | None = None,
    run_id: str | None = None,
    seq: int = 1,
) -> dict[str, Any]:
    """docs/mesaj-bicimi.md (v1.1) Bölüm 1, 2.2 ve 3.1 ile tam uyumlu task_result zarfı."""
    resolved_status = status or ("success" if records else "failed")
    return {
        "envelope": {
            "msg_id": str(uuid.uuid4()),
            "created_at": fetched_at,
            "source_agent": "ajan1",
            "target_agent": "cekirdek",
            "run_id": run_id or str(uuid.uuid4()),
            "seq": seq,
            "msg_type": "task_result",
            "schema_version": "1.0",
        },
        "payload": {
            "task_id": str(uuid.uuid4()),
            "status": resolved_status,
            "output": {
                "kayit_sayisi": len(records),
                "records": len(records),
                "data_ref": data_ref,
                "summary": summary,
                "kayitlar": records,
            },
            "tool_trace": tool_trace,
            "source_ref": {
                "url": source_url,
                "fetched_at": fetched_at,
            },
        },
    }


def _fetch_afad_dom_playwright(url: str, wait_sec: float) -> tuple[int, list[dict[str, Any]], str]:
    """Yalnızca erişim kapısı ALLOWED döndükten sonra çağrılan Playwright DOM okuyucu."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            page = browser.new_page(user_agent=USER_AGENT)
            resp = page.goto(url, wait_until="domcontentloaded", timeout=30000)
            page.wait_for_selector("table tbody tr", timeout=20000)
            time.sleep(wait_sec)
            raw_rows = page.evaluate("""() => {
                const trs = Array.from(document.querySelectorAll('table tbody tr'));
                return trs.slice(0, 80).map(tr => {
                    const tds = Array.from(tr.querySelectorAll('td'));
                    const link = tr.querySelector('a');
                    return {
                        cells: tds.map(td => td.innerText.trim()),
                        href: link ? link.getAttribute('href') : null
                    };
                });
            }""")
            status = resp.status if resp else 0
            err = "" if status == 200 else f"Beklenmeyen HTTP yanıtı: {status or 'yok'}"
            return (0 if status == 200 else 1), raw_rows, err
        finally:
            browser.close()


def _navigate_mgm_playwright(url: str, timeout_ms: int) -> tuple[int, str]:
    """Yalnızca robots.txt kararı ALLOWED döndükten sonra çağrılan MGM Playwright kontrolü."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            resp = page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
            time.sleep(2.0)
            if not resp or resp.status != 200:
                return 1, f"HTTP {resp.status if resp else 'yok'}"
            return 1, "MGM meteorolojik uyarı verisi deprem kayıt şemasından ayrı akış gerektirir."
        finally:
            browser.close()


def _fetch_kandilli_http(url: str) -> tuple[int, str, str]:
    """Kandilli bülteni için tekil HTTP GET isteği."""
    resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=20)
    resp.encoding = "windows-1254"
    if resp.status_code == 200:
        return 0, resp.text, ""
    return 1, "", f"HTTP {resp.status_code}"


def collect_afad_live(
    data_ref: str,
    max_records: int = 20,
    wait_sec: float = 1.5,
    *,
    robots_checker: Callable[[str, str], AccessDecision] = evaluate_robots,
    browser_fetcher: Callable[[str, float], tuple[int, list[dict[str, Any]], str]] = _fetch_afad_dom_playwright,
) -> dict[str, Any]:
    """AFAD için önce robots.txt kararını uygular; ALLOWED değilse hedef sayfayı hiç açmaz."""
    t_rob_start = utc_now_iso()
    decision = robots_checker(AFAD_URL, USER_AGENT)
    t_rob_end = utc_now_iso()
    traces: list[dict[str, Any]] = [{
        "tool": "robots-check",
        "command": f"evaluate_robots('{AFAD_URL}') -> {decision.status.value}: {decision.reason}",
        "started_at": t_rob_start,
        "finished_at": t_rob_end,
        "exit_code": 0 if decision.status is AccessStatus.ALLOWED else 1,
    }]

    if decision.status is not AccessStatus.ALLOWED:
        return build_task_result(
            records=[],
            source_url=AFAD_URL,
            fetched_at=t_rob_end,
            data_ref=data_ref,
            status="failed",
            summary=(
                f"AFAD hedef sayfası açılmadı; robots.txt kararı '{decision.status.value}' "
                f"({decision.reason}). Kullanım dayanağı Issue #57'de netleştirilmektedir."
            ),
            tool_trace=traces,
        )

    t0 = utc_now_iso()
    raw_rows: list[dict[str, Any]] = []
    exit_code = 0
    error_note = ""

    try:
        exit_code, raw_rows, error_note = browser_fetcher(AFAD_URL, wait_sec)
    except Exception as exc:
        exit_code = 1
        error_note = f"{type(exc).__name__}: {exc}"

    t1 = utc_now_iso()
    traces.append({
        "tool": "playwright",
        "command": f"chromium.goto('{AFAD_URL}') + wait_for_selector('table tbody tr') + DOM extract (wait={wait_sec}s)",
        "started_at": t0,
        "finished_at": t1,
        "exit_code": exit_code,
    })
    records = parse_afad_rows(raw_rows, t1, max_records=max_records) if exit_code == 0 else []
    summary = (
        f"AFAD Son Depremler Portalından Playwright Chromium ile {len(records)} gerçek Türkiye deprem kaydı canlı çekildi."
        if records
        else f"AFAD canlı veri toplama başarısız: {error_note or 'uygun Türkiye kaydı bulunamadı.'}"
    )
    return build_task_result(
        records=records,
        source_url=AFAD_URL,
        fetched_at=t1,
        data_ref=data_ref,
        summary=summary,
        tool_trace=traces,
    )


def collect_kandilli_live(
    data_ref: str,
    max_records: int = 20,
    wait_sec: float = 1.5,
    *,
    robots_checker: Callable[[str, str], AccessDecision] = evaluate_robots,
    http_fetcher: Callable[[str], tuple[int, str, str]] = _fetch_kandilli_http,
    allow_academic_404: bool = False,
) -> dict[str, Any]:
    """Kandilli için önce robots.txt kontrolü yapar; engel varsa hedef sayfaya istek atmaz."""
    t_rob_start = utc_now_iso()
    decision = robots_checker(KANDILLI_URL, USER_AGENT)
    t_rob_end = utc_now_iso()
    is_404_academic_ok = (
        allow_academic_404
        and decision.status is AccessStatus.UNKNOWN
        and "HTTP 404" in decision.reason
    )
    allowed_to_proceed = decision.status is AccessStatus.ALLOWED or is_404_academic_ok
    traces: list[dict[str, Any]] = [{
        "tool": "robots-check",
        "command": f"evaluate_robots('{KANDILLI_URL}') -> {decision.status.value}: {decision.reason}",
        "started_at": t_rob_start,
        "finished_at": t_rob_end,
        "exit_code": 0 if allowed_to_proceed else 1,
    }]

    if not allowed_to_proceed:
        return build_task_result(
            records=[],
            source_url=KANDILLI_URL,
            fetched_at=t_rob_end,
            data_ref=data_ref,
            status="failed",
            summary=(
                f"Kandilli hedef sayfası açılmadı; robots.txt kararı '{decision.status.value}' "
                f"({decision.reason})."
            ),
            tool_trace=traces,
        )

    if wait_sec > 0:
        time.sleep(wait_sec)
    t0 = utc_now_iso()
    exit_code = 0
    error_note = ""
    text = ""

    try:
        exit_code, text, error_note = http_fetcher(KANDILLI_URL)
    except Exception as exc:
        exit_code = 1
        error_note = f"{type(exc).__name__}: {exc}"

    t1 = utc_now_iso()
    traces.append({
        "tool": "python-requests",
        "command": f"requests.get('{KANDILLI_URL}') [Kaynak: B.Ü. KRDAE-BDTİM, ticari olmayan akademik kullanım]",
        "started_at": t0,
        "finished_at": t1,
        "exit_code": exit_code,
    })
    records = parse_kandilli_text(text, t1, max_records=max_records) if exit_code == 0 else []
    summary = (
        f"B.Ü. KRDAE-BDTİM Kandilli Rasathanesi bülteninden {len(records)} gerçek Türkiye deprem kaydı canlı çekildi."
        if records
        else f"Kandilli canlı veri toplama başarısız: {error_note or 'uygun Türkiye kaydı bulunamadı.'}"
    )
    return build_task_result(
        records=records,
        source_url=KANDILLI_URL,
        fetched_at=t1,
        data_ref=data_ref,
        summary=summary,
        tool_trace=traces,
    )


def collect_mgm_status(
    data_ref: str,
    timeout_ms: int = 20000,
    *,
    robots_checker: Callable[[str, str], AccessDecision] = evaluate_robots,
    browser_navigator: Callable[[str, int], tuple[int, str]] = _navigate_mgm_playwright,
) -> dict[str, Any]:
    """MGM MeteoUYARI için önce robots.txt kararını uygular; başarısız veya yasaklıysa sayfayı hiç açmaz."""
    t_rob_start = utc_now_iso()
    decision = robots_checker(MGM_UYARI_URL, USER_AGENT)
    t_rob_end = utc_now_iso()
    traces: list[dict[str, Any]] = [{
        "tool": "robots-check",
        "command": f"evaluate_robots('{MGM_UYARI_URL}') -> {decision.status.value}: {decision.reason}",
        "started_at": t_rob_start,
        "finished_at": t_rob_end,
        "exit_code": 0 if decision.status is AccessStatus.ALLOWED else 1,
    }]

    if decision.status is not AccessStatus.ALLOWED:
        return build_task_result(
            records=[],
            source_url=MGM_UYARI_URL,
            fetched_at=t_rob_end,
            data_ref=data_ref,
            status="failed",
            summary=(
                f"MGM MeteoUYARI hedef sayfası açılmadı; robots.txt kararı '{decision.status.value}' "
                f"({decision.reason})."
            ),
            tool_trace=traces,
        )

    t_nav = utc_now_iso()
    error_note = ""
    exit_code = 0
    try:
        exit_code, error_note = browser_navigator(MGM_UYARI_URL, timeout_ms)
    except Exception as exc:
        exit_code = 1
        error_note = f"{type(exc).__name__}: {exc}"

    t1 = utc_now_iso()
    traces.append({
        "tool": "playwright",
        "command": f"chromium.goto('{MGM_UYARI_URL}', timeout={timeout_ms})",
        "started_at": t_nav,
        "finished_at": t1,
        "exit_code": exit_code,
    })
    return build_task_result(
        records=[],
        source_url=MGM_UYARI_URL,
        fetched_at=t1,
        data_ref=data_ref,
        status="failed",
        summary=f"MGM MeteoUYARI canlı çekim tamamlanamadı (deprem şemasına uydurma veri yazılmadı): {error_note}",
        tool_trace=traces,
    )


def run_self_test() -> dict[str, Any]:
    """Ağ erişimi olmadan AFAD ve Kandilli ayrıştırma + sözleşme zarfı doğrulaması yapar."""
    now = utc_now_iso()
    afad_sample = [{
        "cells": ["2026-12-05 15:41:48", "38.13683", "38.11867", "7.0", "ML", "2.9", "Yeşilyurt (Malatya)", "Detay"],
        "href": "/event-detail/601233",
    }]
    kandilli_sample = (
        "2026.12.05 15:21:24  37.9855   36.1412        5.2      -.-  2.8  -.-   "
        "SAIMBEYLI (ADANA)                                 İlksel\n"
    )
    afad_recs = parse_afad_rows(afad_sample, now)
    kandilli_recs = parse_kandilli_text(kandilli_sample, now)
    assert len(afad_recs) == 1 and afad_recs[0]["il_anahtari"] == "MALATYA"
    assert len(kandilli_recs) == 1 and kandilli_recs[0]["il_anahtari"] == "ADANA"
    return build_task_result(
        records=afad_recs,
        source_url=AFAD_URL,
        fetched_at=now,
        data_ref="self-test",
        summary="Ajan 1 çevrimdışı self-test başarılı (AFAD + Kandilli ayrıştırma ve sözleşme doğrulandı).",
        tool_trace=[{
            "tool": "self-test",
            "command": "python src/ajan1_toplayici.py --self-test",
            "started_at": now,
            "finished_at": now,
            "exit_code": 0,
        }],
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="EMİN SİGORTA — Ajan 1 Canlı Web Veri Toplayıcı")
    parser.add_argument("--source", choices=("afad", "kandilli", "mgm"), default="afad", help="Veri kaynağı")
    parser.add_argument("--output", type=Path, help="Çıktı JSON dosya yolu")
    parser.add_argument("--max-records", type=int, default=20, help="En fazla kayıt sayısı")
    parser.add_argument("--wait-sec", type=float, default=1.5, help="İstek bekleme süresi (saniye)")
    parser.add_argument("--self-test", action="store_true", help="Ağ erişimi olmadan ayrıştırma ve şema doğrulaması")
    args = parser.parse_args()

    if args.self_test:
        result = run_self_test()
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    default_outputs = {
        "afad": Path("data/ajan1/afad/afad-canli-task-result.json"),
        "kandilli": Path("data/ajan1/kandilli/kandilli-canli-task-result.json"),
        "mgm": Path("data/ajan1/mgm/mgm-durum-task-result.json"),
    }
    out_path = args.output or default_outputs[args.source]
    data_ref = out_path.as_posix()

    if args.source == "afad":
        result = collect_afad_live(data_ref=data_ref, max_records=args.max_records, wait_sec=args.wait_sec)
    elif args.source == "kandilli":
        result = collect_kandilli_live(data_ref=data_ref, max_records=args.max_records, wait_sec=args.wait_sec)
    else:
        result = collect_mgm_status(data_ref=data_ref)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[{args.source.upper()}] status={result['payload']['status']} records={result['payload']['output']['kayit_sayisi']} -> {out_path}")
    return 0 if result["payload"]["status"] == "success" else 1


if __name__ == "__main__":
    raise SystemExit(main())
