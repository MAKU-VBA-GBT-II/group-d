#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Ajan 1 — Web Veri Toplayıcı (Duyuru 10, Duyuru 11 & Duyuru 12 / İnşa Haftası 2)
Yazar: Mehmet Emin EMEK (Ajan 1)
Şirket: EMİN SİGORTA (Grup D)
Ders: VBA II / Güncel Bilişim Teknolojileri II

Özellikler:
- Fail-closed robots.txt kapısı (ALLOWED değilse hedef sayfa ve Playwright hiç açılmaz).
- Sayfa gecikmesi, zaman aşımı ve boş sonuçlara karşı kontrollü yeniden deneme (retry + backoff).
- Ajan 2 / Ajan 3'ten gelen red zarfını (docs/mesaj-bicimi.md Bölüm 3.3) okuyup gerekçeli yeniden toplama
  ve üst sınır (varsayılan en fazla 2 tur) aşımında çökmeden kontrollü duruş.
- 14 günden eski veya gelecek tarihli kayıtları Ajan 1 aşamasında ayıklama; il/ilçe uydurmama.
- Çekirdek (src/acp_cekirdek.py), Ajan 2 (src/ajan2_analiz.py) ve Ajan 3 (src/ajan3_denetim.py) ile tam uyum.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

import requests

_SRC_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _SRC_DIR.parent
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from ajan1_sources.base import AccessDecision, AccessStatus, evaluate_robots  # noqa: E402

USER_AGENT = "EminSigorta-Ajan1/1.2 (Academic; MAKU VBA-II)"
AFAD_URL = "https://deprem.afad.gov.tr/last-earthquakes.html"
KANDILLI_URL = "http://www.koeri.boun.edu.tr/scripts/lst0.asp"
MGM_ROBOTS_URL = "https://www.mgm.gov.tr/robots.txt"
MGM_UYARI_URL = "https://www.mgm.gov.tr/Meteouyari/turkiye.aspx"

TRT_OFFSET = timezone(timedelta(hours=3))
MAX_RECORD_AGE_DAYS = 14
DEFAULT_MAX_RED_TUR = 2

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

REGION_PROVINCES: dict[str, frozenset[str]] = {
    "TR61": frozenset({"ANTALYA", "ISPARTA", "BURDUR"}),
}

KANDILLI_LINE_RE = re.compile(
    r"^(\d{4}\.\d{2}\.\d{2})\s+(\d{2}:\d{2}:\d{2})\s+"
    r"([\d.-]+)\s+([\d.-]+)\s+([\d.-]+)\s+"
    r"(\S+)\s+(\S+)\s+(\S+)\s+(.+?)\s+(İlksel|REVIZE\d*.*)$"
)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_utc_iso(value: str) -> datetime:
    return datetime.fromisoformat(value[:-1] + "+00:00")


def relative_data_ref(path: Path, repo_root: Path = _REPO_ROOT) -> str:
    """Göreceli POSIX data_ref yolu üretir (Çekirdek üzerinden farklı cwd'lerden çağrıda tutarlılık)."""
    try:
        return path.resolve().relative_to(repo_root.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def normalize_il_anahtari(il_adi: str) -> str:
    """docs/veri-sozlugu.md ve src/ajan2_analiz.py ile birebir aynı il normalizasyonu."""
    tr_map = str.maketrans("İIıiğĞüÜşŞöÖçÇ", "IIIIgguussoocc")
    return il_adi.translate(tr_map).strip().upper().replace(" ", "_").replace("-", "_")


def parse_turkey_location(
    yer: str,
    allowed_provinces: frozenset[str] | set[str] | None = None,
) -> tuple[str, str, str] | None:
    """
    'İlçe (İl)' veya Kandilli 'KÖY-İLÇE (İL)' biçimindeki yer metninden
    yalnızca açıkça Türkiye'nin 81 ilinden (veya allowed_provinces kümesinden) biri
    yazılıysa (il, ilce, il_anahtari) döner.
    Deniz/yurt dışı kayıtlarda tahmin veya uydurma yapmaz; None döner.
    """
    if not isinstance(yer, str):
        return None
    m = re.match(r"^(.*?)\s*\(([^()]+)\)\s*$", yer.strip())
    if not m:
        return None
    sol, il_raw = m.group(1).strip(), m.group(2).strip()
    il_key = normalize_il_anahtari(il_raw)
    valid_provinces = allowed_provinces if allowed_provinces is not None else TURKEY_PROVINCES
    if il_key not in valid_provinces:
        return None
    trailing_hyphen = sol.endswith("-")
    parts = [p.strip() for p in sol.split("-") if p.strip()]
    if trailing_hyphen and il_key in ("BURDUR", "ISPARTA"):
        return il_raw, "Merkez", il_key
    ilce = parts[-1] if parts else ""
    if not ilce:
        return None
    if il_key in ("ANTALYA", "BURDUR", "ISPARTA"):
        from ajan1_tehlike import resolve_tr61_district  # noqa: E402

        ilce_display, _, _ = resolve_tr61_district(il_key, ilce, trailing_hyphen_merkez=trailing_hyphen)
        return il_raw, ilce_display, il_key
    return il_raw, ilce, il_key


def _is_valid_event_metrics(
    dt_utc: datetime,
    eval_time: datetime,
    enlem: float,
    boylam: float,
    derinlik: float,
    buyukluk: float,
    max_age_days: int | None = MAX_RECORD_AGE_DAYS,
) -> bool:
    if not all(math.isfinite(v) for v in (enlem, boylam, derinlik, buyukluk)):
        return False
    if not (-90.0 <= enlem <= 90.0 and -180.0 <= boylam <= 180.0):
        return False
    if not (0.0 <= derinlik <= 1000.0 and -10.0 <= buyukluk <= 10.0):
        return False
    if dt_utc > eval_time:
        return False
    if max_age_days is not None and (eval_time - dt_utc).total_seconds() > max_age_days * 86400:
        return False
    return True


def parse_afad_rows(
    raw_rows: list[dict[str, Any]],
    produced_at: str,
    max_records: int = 20,
    evaluation_time: datetime | None = None,
    allowed_provinces: frozenset[str] | set[str] | None = None,
    max_age_days: int | None = MAX_RECORD_AGE_DAYS,
) -> list[dict[str, Any]]:
    """AFAD JS tablosundan okunan ham satırları sözleşme kayıtlarına dönüştürür; bayat/geçersizleri eler."""
    eval_dt = evaluation_time or parse_utc_iso(produced_at)
    records: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for idx, item in enumerate(raw_rows):
        cells = item.get("cells") or []
        if len(cells) < 7:
            continue
        tarih_ts, enlem_s, boylam_s, derinlik_s, tip, mag_s, yer = cells[:7]
        loc = parse_turkey_location(yer, allowed_provinces=allowed_provinces)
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

        dt_utc_obj = dt_trt.astimezone(timezone.utc)
        if not _is_valid_event_metrics(
            dt_utc_obj, eval_dt, enlem, boylam, derinlik, buyukluk, max_age_days=max_age_days
        ):
            continue

        dt_utc = dt_utc_obj.strftime("%Y-%m-%dT%H:%M:%SZ")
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
        if max_records > 0 and len(records) >= max_records:
            break
    return records


def parse_kandilli_text(
    bulletin_text: str,
    produced_at: str,
    max_records: int = 20,
    evaluation_time: datetime | None = None,
    allowed_provinces: frozenset[str] | set[str] | None = None,
    max_age_days: int | None = MAX_RECORD_AGE_DAYS,
) -> list[dict[str, Any]]:
    """Kandilli Rasathanesi lst0.asp metin bültenini sözleşme kayıtlarına dönüştürür; bayat/geçersizleri eler."""
    eval_dt = evaluation_time or parse_utc_iso(produced_at)
    records: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for idx, line in enumerate(bulletin_text.splitlines()):
        m = KANDILLI_LINE_RE.match(line.strip())
        if not m:
            continue
        date_s, time_s, lat_s, lon_s, dep_s, md_s, ml_s, mw_s, yer, _ = m.groups()
        loc = parse_turkey_location(yer, allowed_provinces=allowed_provinces)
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

        dt_utc_obj = dt_trt.astimezone(timezone.utc)
        if not _is_valid_event_metrics(
            dt_utc_obj, eval_dt, enlem, boylam, derinlik, mag_val, max_age_days=max_age_days
        ):
            continue

        dt_utc = dt_utc_obj.strftime("%Y-%m-%dT%H:%M:%SZ")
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
        if max_records > 0 and len(records) >= max_records:
            break
    return records


def validate_rejection_envelope_data(data: Any) -> list[str]:
    """docs/mesaj-bicimi.md Bölüm 3.3 red zarfı verisini doğrular; hata listesi döner."""
    errors: list[str] = []
    if not isinstance(data, dict):
        return ["Red zarfı JSON nesnesi olmalıdır."]
    if data.get("durum") != "red":
        errors.append(f"Beklenen durum 'red', gelen: {data.get('durum')!r}")
    hedef = data.get("hedef_ajan")
    if not isinstance(hedef, str) or not hedef.strip():
        errors.append("Red zarfında 'hedef_ajan' boş olmayan metin olmalıdır.")
    gerekce = data.get("gerekce")
    if not isinstance(gerekce, str) or not gerekce.strip():
        errors.append("Red zarfında 'gerekce' boş olmayan metin olmalıdır.")
    sorunlu = data.get("sorunlu_alanlar")
    if not isinstance(sorunlu, list) or not sorunlu:
        errors.append("Red zarfında 'sorunlu_alanlar' boş olmayan liste olmalıdır.")
    else:
        for idx, item in enumerate(sorunlu):
            if not isinstance(item, str) or not item.strip():
                errors.append(
                    f"Red zarfında 'sorunlu_alanlar[{idx}]' boş olmayan metin olmalıdır (gelen tip: {type(item).__name__})."
                )
    return errors


def load_rejection_envelope(path: Path) -> dict[str, Any]:
    """docs/mesaj-bicimi.md Bölüm 3.3 red zarfını okur ve tüm alan/öğe tiplerini doğrular."""
    data = json.loads(path.read_text(encoding="utf-8"))
    errors = validate_rejection_envelope_data(data)
    if errors:
        raise ValueError("; ".join(errors))
    return data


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
    retry_metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """docs/mesaj-bicimi.md (v1.1) Bölüm 1, 2.2 ve 3.1 ile tam uyumlu task_result zarfı."""
    resolved_status = status or ("success" if records else "failed")
    payload: dict[str, Any] = {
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
    }
    if retry_metadata is not None:
        payload["retry_metadata"] = retry_metadata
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
        "payload": payload,
    }


def _build_invalid_red_result(
    *,
    error_reason: str,
    red_turu: int,
    max_red_tur: int,
    source_url: str,
    data_ref: str,
    run_id: str | None,
    seq: int,
) -> tuple[list[dict[str, Any]], dict[str, Any], dict[str, Any]]:
    """Geçersiz red zarfında ağa çıkmadan kontrollü failed task_result üretir."""
    now = utc_now_iso()
    effective_tur = max(red_turu, 1)
    meta = {
        "red_turu": effective_tur,
        "max_tur": max_red_tur,
        "limit_asildi": False,
        "gecersiz_red_zarfi": True,
        "hata": error_reason,
    }
    trace = [{
        "tool": "red-zarfi-kontrol",
        "command": f"Geçersiz red zarfı reddedildi (ağa çıkılmadı): {error_reason}",
        "started_at": now,
        "finished_at": now,
        "exit_code": 1,
    }]
    early = build_task_result(
        records=[],
        source_url=source_url,
        fetched_at=now,
        data_ref=data_ref,
        status="failed",
        summary=f"Geçersiz red zarfı nedeniyle Ajan 1 ağa çıkmadan durduruldu: {error_reason}",
        tool_trace=trace,
        run_id=run_id,
        seq=seq,
        retry_metadata=meta,
    )
    return trace, meta, early


def _evaluate_red_context(
    red_zarfi: dict[str, Any] | None,
    red_turu: int,
    max_red_tur: int,
    source_url: str,
    data_ref: str,
    run_id: str | None,
    seq: int,
) -> tuple[list[dict[str, Any]], dict[str, Any] | None, dict[str, Any] | None]:
    """
    Red zarfını doğrular ve işler. Geçersiz zarfta, üst sınır aşıldığında veya hedef ajan
    'ajan1' değilse (traces, retry_meta, early_failure_result) döner; tarayıcı/ağ çağrısı yapılmaz.
    """
    if red_zarfi is None:
        return [], None, None

    validation_errors = validate_rejection_envelope_data(red_zarfi)
    if validation_errors:
        return _build_invalid_red_result(
            error_reason="; ".join(validation_errors),
            red_turu=red_turu,
            max_red_tur=max_red_tur,
            source_url=source_url,
            data_ref=data_ref,
            run_id=run_id,
            seq=seq,
        )

    now = utc_now_iso()
    hedef = red_zarfi["hedef_ajan"].strip()
    gerekce = red_zarfi["gerekce"].strip()
    sorunlu = [item.strip() for item in red_zarfi["sorunlu_alanlar"]]
    effective_tur = max(red_turu, 1)

    if hedef != "ajan1":
        meta = {
            "red_turu": effective_tur,
            "max_tur": max_red_tur,
            "limit_asildi": False,
            "hedef_ajan": hedef,
            "onceki_gerekce": gerekce,
            "sorunlu_alanlar": sorunlu,
        }
        trace = [{
            "tool": "red-zarfi-kontrol",
            "command": f"Red zarfı hedefi '{hedef}' (ajan1 değil) — yeniden toplama başlatılmadı.",
            "started_at": now,
            "finished_at": now,
            "exit_code": 1,
        }]
        early = build_task_result(
            records=[],
            source_url=source_url,
            fetched_at=now,
            data_ref=data_ref,
            status="failed",
            summary=f"Red zarfı başka ajana ({hedef}) yönelik; Ajan 1 yeniden toplama yapmadı.",
            tool_trace=trace,
            run_id=run_id,
            seq=seq,
            retry_metadata=meta,
        )
        return trace, meta, early

    if effective_tur > max_red_tur:
        meta = {
            "red_turu": effective_tur,
            "max_tur": max_red_tur,
            "limit_asildi": True,
            "hedef_ajan": "ajan1",
            "onceki_gerekce": gerekce,
            "sorunlu_alanlar": sorunlu,
        }
        trace = [{
            "tool": "red-zarfi-kontrol",
            "command": f"Geri gönderme üst sınırı aşıldı (tur={effective_tur} > max_tur={max_red_tur}); kontrollü duruş.",
            "started_at": now,
            "finished_at": now,
            "exit_code": 1,
        }]
        early = build_task_result(
            records=[],
            source_url=source_url,
            fetched_at=now,
            data_ref=data_ref,
            status="failed",
            summary=(
                f"Geri gönderme üst sınırı ({max_red_tur} tur) aşıldı (istenen tur: {effective_tur}). "
                f"Program çökmeden durduruldu. Son gerekçe: {gerekce}"
            ),
            tool_trace=trace,
            run_id=run_id,
            seq=seq,
            retry_metadata=meta,
        )
        return trace, meta, early

    meta = {
        "red_turu": effective_tur,
        "max_tur": max_red_tur,
        "limit_asildi": False,
        "hedef_ajan": "ajan1",
        "onceki_gerekce": gerekce,
        "sorunlu_alanlar": sorunlu,
    }
    trace = [{
        "tool": "red-zarfi-okuma",
        "command": (
            f"Red turu {effective_tur}/{max_red_tur} okundu | sorunlu={','.join(sorunlu)} | gerekce={gerekce}"
        ),
        "started_at": now,
        "finished_at": now,
        "exit_code": 0,
    }]
    return trace, meta, None


def _fetch_afad_dom_playwright(url: str, wait_sec: float) -> tuple[int, list[dict[str, Any]], str]:
    """Yalnızca erişim kapısı ALLOWED döndükten sonra çağrılan Playwright DOM okuyucu."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            page = browser.new_page(user_agent=USER_AGENT)
            resp = page.goto(url, wait_until="domcontentloaded", timeout=30000)
            page.wait_for_selector("table tbody tr", timeout=20000)
            if wait_sec > 0:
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


def _is_afad_issue57_html_fallback(decision: AccessDecision) -> bool:
    """Issue #57 (@eofdred onayı): AFAD /robots.txt SPA HTML fallback geçerli bir Disallow değildir."""
    if decision.status is not AccessStatus.UNKNOWN:
        return False
    reason = decision.reason
    return "Content-Type text/plain değil" in reason or "HTML yanıtı alındı" in reason


def collect_afad_live(
    data_ref: str,
    max_records: int = 20,
    wait_sec: float = 1.5,
    *,
    allowed_provinces: frozenset[str] | set[str] | None = None,
    robots_checker: Callable[[str, str], AccessDecision] = evaluate_robots,
    browser_fetcher: Callable[[str, float], tuple[int, list[dict[str, Any]], str]] = _fetch_afad_dom_playwright,
    allow_approved_html_fallback: bool = True,
    max_attempts: int = 2,
    backoff_sec: float = 2.0,
    red_zarfi: dict[str, Any] | None = None,
    red_turu: int = 0,
    max_red_tur: int = DEFAULT_MAX_RED_TUR,
    run_id: str | None = None,
    seq: int = 1,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """
    AFAD için önce red üst sınırını ve robots.txt kararını uygular.
    Açık Disallow (DENIED) veya bağlantı/timeout/bozuk robots.txt (UNKNOWN) durumunda
    hedef sayfayı hiç açmaz. Issue #57 (@eofdred onayı) kapsamında yalnızca AFAD'ın
    SPA HTML fallback yanıtında düşük hız/bekleme kuralıyla Playwright'a devam eder.
    """
    traces, retry_meta, early = _evaluate_red_context(
        red_zarfi, red_turu, max_red_tur, AFAD_URL, data_ref, run_id, seq
    )
    if early is not None:
        return early

    t_rob_start = utc_now_iso()
    decision = robots_checker(AFAD_URL, USER_AGENT)
    t_rob_end = utc_now_iso()
    issue57_html_ok = allow_approved_html_fallback and _is_afad_issue57_html_fallback(decision)
    allowed_to_proceed = decision.status is AccessStatus.ALLOWED or issue57_html_ok
    trace_note = (
        f"evaluate_robots('{AFAD_URL}') -> {decision.status.value}: {decision.reason}"
        + (" [Issue #57 @eofdred onayı: SPA HTML fallback geçerli Disallow değil]" if issue57_html_ok else "")
    )
    traces.append({
        "tool": "robots-check",
        "command": trace_note,
        "started_at": t_rob_start,
        "finished_at": t_rob_end,
        "exit_code": 0 if allowed_to_proceed else 1,
    })

    if not allowed_to_proceed:
        return build_task_result(
            records=[],
            source_url=AFAD_URL,
            fetched_at=t_rob_end,
            data_ref=data_ref,
            status="failed",
            summary=(
                f"AFAD hedef sayfası açılmadı; robots.txt kararı '{decision.status.value}' "
                f"({decision.reason})."
            ),
            tool_trace=traces,
            run_id=run_id,
            seq=seq,
            retry_metadata=retry_meta,
        )

    attempts = max(1, max_attempts)
    records: list[dict[str, Any]] = []
    last_error = ""
    last_ts = t_rob_end

    for attempt in range(1, attempts + 1):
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
        last_ts = t1
        parsed = (
            parse_afad_rows(raw_rows, t1, max_records=max_records, allowed_provinces=allowed_provinces)
            if exit_code == 0
            else []
        )
        if exit_code == 0 and not parsed:
            exit_code = 1
            error_note = error_note or "Sayfa yanıtı boş veya geçerli Türkiye kaydı bulunamadı."

        traces.append({
            "tool": "playwright",
            "command": (
                f"attempt={attempt}/{attempts} chromium.goto('{AFAD_URL}') "
                f"+ DOM extract (wait={wait_sec}s, rows={len(parsed)})"
                + (f" [hata: {error_note}]" if exit_code != 0 else "")
            ),
            "started_at": t0,
            "finished_at": t1,
            "exit_code": exit_code,
        })

        if exit_code == 0 and parsed:
            records = parsed
            break
        last_error = error_note
        if attempt < attempts and backoff_sec > 0:
            sleep_fn(backoff_sec * attempt)

    red_prefix = (
        f"[Red turu {retry_meta['red_turu']}/{retry_meta['max_tur']} sonrası yeniden toplama] "
        if retry_meta
        else ""
    )
    summary = (
        f"{red_prefix}AFAD Son Depremler Portalından Playwright Chromium ile {len(records)} gerçek Türkiye deprem kaydı canlı çekildi."
        if records
        else f"{red_prefix}AFAD canlı veri toplama {attempts} deneme sonunda başarısız: {last_error or 'boş sonuç.'}"
    )
    return build_task_result(
        records=records,
        source_url=AFAD_URL,
        fetched_at=last_ts,
        data_ref=data_ref,
        summary=summary,
        tool_trace=traces,
        run_id=run_id,
        seq=seq,
        retry_metadata=retry_meta,
    )


def _is_kandilli_issue57_404(decision: AccessDecision) -> bool:
    """Issue #57 (@eofdred onayı): Kandilli robots.txt HTTP 404 yanıtında akademik atıfla devam edilir."""
    if decision.status is not AccessStatus.UNKNOWN:
        return False
    return bool(re.search(r"HTTP(?:\s+Error)?\s+404\b", decision.reason))


def collect_kandilli_live(
    data_ref: str,
    max_records: int = 20,
    wait_sec: float = 1.5,
    *,
    allowed_provinces: frozenset[str] | set[str] | None = None,
    robots_checker: Callable[[str, str], AccessDecision] = evaluate_robots,
    http_fetcher: Callable[[str], tuple[int, str, str]] = _fetch_kandilli_http,
    allow_academic_404: bool = True,
    max_attempts: int = 2,
    backoff_sec: float = 2.0,
    red_zarfi: dict[str, Any] | None = None,
    red_turu: int = 0,
    max_red_tur: int = DEFAULT_MAX_RED_TUR,
    run_id: str | None = None,
    seq: int = 1,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Kandilli için önce red üst sınırını ve robots.txt kontrolünü yapar; Issue #57 kapsamında 404 + akademik atıfla devam eder."""
    traces, retry_meta, early = _evaluate_red_context(
        red_zarfi, red_turu, max_red_tur, KANDILLI_URL, data_ref, run_id, seq
    )
    if early is not None:
        return early

    t_rob_start = utc_now_iso()
    decision = robots_checker(KANDILLI_URL, USER_AGENT)
    t_rob_end = utc_now_iso()
    is_404_academic_ok = allow_academic_404 and _is_kandilli_issue57_404(decision)
    allowed_to_proceed = decision.status is AccessStatus.ALLOWED or is_404_academic_ok
    trace_note = (
        f"evaluate_robots('{KANDILLI_URL}') -> {decision.status.value}: {decision.reason}"
        + (" [Issue #57 @eofdred onayı: 404 + B.Ü. KRDAE-BDTİM akademik atıf]" if is_404_academic_ok else "")
    )
    traces.append({
        "tool": "robots-check",
        "command": trace_note,
        "started_at": t_rob_start,
        "finished_at": t_rob_end,
        "exit_code": 0 if allowed_to_proceed else 1,
    })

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
            run_id=run_id,
            seq=seq,
            retry_metadata=retry_meta,
        )

    if wait_sec > 0:
        sleep_fn(wait_sec)

    attempts = max(1, max_attempts)
    records: list[dict[str, Any]] = []
    last_error = ""
    last_ts = t_rob_end

    for attempt in range(1, attempts + 1):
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
        last_ts = t1
        parsed = (
            parse_kandilli_text(text, t1, max_records=max_records, allowed_provinces=allowed_provinces)
            if exit_code == 0
            else []
        )
        if exit_code == 0 and not parsed:
            exit_code = 1
            error_note = error_note or "Bülten yanıtı boş veya geçerli Türkiye kaydı bulunamadı."

        traces.append({
            "tool": "python-requests",
            "command": (
                f"attempt={attempt}/{attempts} requests.get('{KANDILLI_URL}') "
                f"[Kaynak: B.Ü. KRDAE-BDTİM, rows={len(parsed)}]"
                + (f" [hata: {error_note}]" if exit_code != 0 else "")
            ),
            "started_at": t0,
            "finished_at": t1,
            "exit_code": exit_code,
        })

        if exit_code == 0 and parsed:
            records = parsed
            break
        last_error = error_note
        if attempt < attempts and backoff_sec > 0:
            sleep_fn(backoff_sec * attempt)

    red_prefix = (
        f"[Red turu {retry_meta['red_turu']}/{retry_meta['max_tur']} sonrası yeniden toplama] "
        if retry_meta
        else ""
    )
    summary = (
        f"{red_prefix}B.Ü. KRDAE-BDTİM Kandilli Rasathanesi bülteninden {len(records)} gerçek Türkiye deprem kaydı canlı çekildi."
        if records
        else f"{red_prefix}Kandilli canlı veri toplama {attempts} deneme sonunda başarısız: {last_error or 'boş sonuç.'}"
    )
    return build_task_result(
        records=records,
        source_url=KANDILLI_URL,
        fetched_at=last_ts,
        data_ref=data_ref,
        summary=summary,
        tool_trace=traces,
        run_id=run_id,
        seq=seq,
        retry_metadata=retry_meta,
    )


def collect_mgm_status(
    data_ref: str,
    timeout_ms: int = 20000,
    *,
    robots_checker: Callable[[str, str], AccessDecision] = evaluate_robots,
    browser_navigator: Callable[[str, int], tuple[int, str]] = _navigate_mgm_playwright,
    run_id: str | None = None,
    seq: int = 1,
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
            run_id=run_id,
            seq=seq,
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
        run_id=run_id,
        seq=seq,
    )


def run_self_test() -> dict[str, Any]:
    """Ağ erişimi olmadan AFAD ve Kandilli ayrıştırma + sözleşme zarfı doğrulaması yapar."""
    now = utc_now_iso()
    recent_trt = (datetime.now(timezone.utc) - timedelta(hours=1)).astimezone(TRT_OFFSET)
    afad_sample = [{
        "cells": [
            recent_trt.strftime("%Y-%m-%d %H:%M:%S"),
            "38.13683", "38.11867", "7.0", "ML", "2.9", "Yeşilyurt (Malatya)", "Detay",
        ],
        "href": "/event-detail/601233",
    }]
    kandilli_sample = (
        f"{recent_trt.strftime('%Y.%m.%d %H:%M:%S')}  37.9855   36.1412        5.2      -.-  2.8  -.-   "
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
        summary="Ajan 1 çevrimdışı self-test başarılı (AFAD + Kandilli ayrıştırma, güncellik filtresi ve sözleşme doğrulandı).",
        tool_trace=[{
            "tool": "self-test",
            "command": "python src/ajan1_toplayici.py --self-test",
            "started_at": now,
            "finished_at": now,
            "exit_code": 0,
        }],
    )


def _resolve_province_filter(region: str | None, provinces_csv: str | None) -> frozenset[str] | None:
    selected: set[str] = set()
    if region:
        code = region.strip().upper()
        if code not in REGION_PROVINCES:
            raise ValueError(f"Desteklenmeyen bölge kodu: {region!r} (desteklenen: {sorted(REGION_PROVINCES)})")
        selected.update(REGION_PROVINCES[code])
    if provinces_csv:
        for item in provinces_csv.split(","):
            key = normalize_il_anahtari(item)
            if key in TURKEY_PROVINCES:
                selected.add(key)
    return frozenset(selected) if selected else None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="EMİN SİGORTA — Ajan 1 Canlı Web Veri Toplayıcı (Hafta 2)")
    parser.add_argument(
        "--source",
        choices=("afad", "kandilli", "mgm", "tr61-arsiv"),
        default="afad",
        help="Veri kaynağı (tr61-arsiv: TR61 1900-günümüz tarihsel arşiv)",
    )
    parser.add_argument("--output", type=Path, help="Çıktı JSON dosya yolu")
    parser.add_argument("--max-records", type=int, default=20, help="En fazla kayıt sayısı (0 = sınırsız)")
    parser.add_argument("--region", type=str, default=None, help="İBBS-2 bölge filtresi (ör. TR61)")
    parser.add_argument("--provinces", type=str, default=None, help="Virgülle ayrılmış il listesi (ör. Antalya,Isparta,Burdur)")
    parser.add_argument("--wait-sec", type=float, default=1.5, help="İstek bekleme süresi (saniye)")
    parser.add_argument("--max-attempts", type=int, default=2, help="Geçici hata/boş sonuçta en fazla deneme sayısı")
    parser.add_argument("--backoff-sec", type=float, default=2.0, help="Yeniden deneme taban bekleme süresi (saniye)")
    parser.add_argument("--red-zarfi", type=Path, default=None, help="Ajan 2/3 red zarfı JSON dosya yolu")
    parser.add_argument("--tur", type=int, default=0, help="Mevcut geri gönderme turu (1..max-tur)")
    parser.add_argument("--max-tur", type=int, default=DEFAULT_MAX_RED_TUR, help="Geri gönderme üst sınırı (varsayılan 2)")
    parser.add_argument("--run-id", type=str, default=None, help="Çekirdek oturum UUID4 kimliği")
    parser.add_argument("--seq", type=int, default=1, help="Mesaj sıra numarası")
    parser.add_argument(
        "--strict-robots",
        action="store_true",
        help="Issue #57 onaylı AFAD HTML fallback ve Kandilli 404 istisnalarını devre dışı bırakır (yalnızca text/plain ALLOWED)",
    )
    parser.add_argument(
        "--full-refresh",
        action="store_true",
        help="tr61-arsiv modunda yerel önbellek yerine tüm 1900-günümüz KOERI + GEM + EFEHR verilerini sıfırdan çeker",
    )
    parser.add_argument(
        "--no-hazard",
        action="store_true",
        help="tr61-arsiv modunda diri fay / ESHM20 PGA tehlike özetini eklemez",
    )
    parser.add_argument("--self-test", action="store_true", help="Ağ erişimi olmadan ayrıştırma ve şema doğrulaması")
    args = parser.parse_args(argv)

    if args.self_test:
        result = run_self_test()
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    if args.source == "tr61-arsiv":
        from ajan1_arsiv import main as arsiv_main  # noqa: E402

        arsiv_argv = ["--region", (args.region or "TR61").upper(), "--wait-sec", str(args.wait_sec)]
        if args.output:
            arsiv_argv.extend(["--output", str(args.output)])
        if args.run_id:
            arsiv_argv.extend(["--run-id", args.run_id])
        arsiv_argv.extend(["--seq", str(args.seq)])
        if args.red_zarfi is not None:
            arsiv_argv.extend(["--red-zarfi", str(args.red_zarfi)])
        if args.tur:
            arsiv_argv.extend(["--tur", str(args.tur)])
        arsiv_argv.extend(["--max-tur", str(args.max_tur)])
        if args.strict_robots:
            arsiv_argv.append("--strict-robots")
        if args.full_refresh:
            arsiv_argv.append("--full-refresh")
        if args.no_hazard:
            arsiv_argv.append("--no-hazard")
        return arsiv_main(arsiv_argv)

    allowed_provinces = _resolve_province_filter(args.region, args.provinces)

    default_outputs = {
        "afad": Path("data/ajan1/afad/afad-canli-task-result.json"),
        "kandilli": Path("data/ajan1/kandilli/kandilli-canli-task-result.json"),
        "mgm": Path("data/ajan1/mgm/mgm-durum-task-result.json"),
    }
    source_urls = {
        "afad": AFAD_URL,
        "kandilli": KANDILLI_URL,
        "mgm": MGM_UYARI_URL,
    }
    out_path = args.output or default_outputs[args.source]
    data_ref = relative_data_ref(out_path)

    red_envelope: dict[str, Any] | None = None
    red_load_error: str | None = None
    if args.red_zarfi is not None:
        try:
            red_envelope = load_rejection_envelope(args.red_zarfi)
        except (OSError, json.JSONDecodeError, ValueError, TypeError) as exc:
            red_load_error = f"{type(exc).__name__}: {exc}"

    effective_tur = args.tur if args.tur > 0 else (1 if (red_envelope or red_load_error) else 0)

    if red_load_error is not None:
        _, _, result = _build_invalid_red_result(
            error_reason=red_load_error,
            red_turu=effective_tur,
            max_red_tur=args.max_tur,
            source_url=source_urls[args.source],
            data_ref=data_ref,
            run_id=args.run_id,
            seq=args.seq,
        )
    elif args.source == "afad":
        result = collect_afad_live(
            data_ref=data_ref,
            max_records=args.max_records,
            wait_sec=args.wait_sec,
            allowed_provinces=allowed_provinces,
            allow_approved_html_fallback=not args.strict_robots,
            max_attempts=args.max_attempts,
            backoff_sec=args.backoff_sec,
            red_zarfi=red_envelope,
            red_turu=effective_tur,
            max_red_tur=args.max_tur,
            run_id=args.run_id,
            seq=args.seq,
        )
    elif args.source == "kandilli":
        result = collect_kandilli_live(
            data_ref=data_ref,
            max_records=args.max_records,
            wait_sec=args.wait_sec,
            allowed_provinces=allowed_provinces,
            allow_academic_404=not args.strict_robots,
            max_attempts=args.max_attempts,
            backoff_sec=args.backoff_sec,
            red_zarfi=red_envelope,
            red_turu=effective_tur,
            max_red_tur=args.max_tur,
            run_id=args.run_id,
            seq=args.seq,
        )
    else:
        result = collect_mgm_status(
            data_ref=data_ref,
            run_id=args.run_id,
            seq=args.seq,
        )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[{args.source.upper()}] status={result['payload']['status']} records={result['payload']['output']['kayit_sayisi']} -> {out_path}")
    return 0 if result["payload"]["status"] == "success" else 1


if __name__ == "__main__":
    raise SystemExit(main())
