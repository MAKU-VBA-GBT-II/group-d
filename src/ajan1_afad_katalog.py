#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Ajan 1 — AFAD Deprem Kataloğu Tarihsel Veri Toplayıcı (Playwright, UTC)
Şirket: EMİN SİGORTA (Grup D) — Issue #121

AFAD'ın güncel API v2 servisi (`servisnet...event/filter`) yalnızca son 1.000 olayı (~5 gün)
döndürdüğü için tarihsel kayıtlar AFAD Deprem Kataloğu (`https://deprem.afad.gov.tr/event-catalog`)
üzerinden Playwright Chromium ile yıl yıl, istekler arasında bekleyerek ve **UTC** modunda toplanır.

Özellikler:
- Açılışta Türkiye saati (TSİ) ile gelen katalog sayfası filtre ve tablo tarafında **UTC** moduna
  alınır (tarihsel yaz/kış saati UTC+2/UTC+3 kaymaları dahil saat farkı sıfırlanır); tablo başlığı
  `UTC` doğrulanamazsa açıkça TRT->UTC dönüşümü uygulanır.
- Deniz/açık deniz kayıtları (`Akdeniz - [...]`, `Ege Denizi - [...]`, `Körfezi` vb.) karasal ilçe
  hesabını bozmamak için bilinçli olarak ayrılır ve istatistiklerde raporlanır.
- Yalnızca deprem (`Earthquake`) olay tipi seçilir; patlatma kayıtları dışlanır.
- Katalog erişilemezse veya Playwright hata verirse program çökmez; kontrollü hata/kısmi durum
  döndürerek Ajan 1'in Kandilli arşiviyle devam etmesini sağlar.
"""

from __future__ import annotations

import csv
import io
import math
import re
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable

_SRC_DIR = Path(__file__).resolve().parent
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from ajan1_sources.base import AccessDecision, AccessStatus, evaluate_robots  # noqa: E402
from ajan1_toplayici import (  # noqa: E402
    TRT_OFFSET,
    USER_AGENT,
    _is_afad_issue57_html_fallback,
    normalize_il_anahtari,
    utc_now_iso,
)

AFAD_CATALOG_URL = "https://deprem.afad.gov.tr/event-catalog"

# AFAD katalog <select name="province"> il plaka kodları
AFAD_PROVINCE_CODES: dict[str, tuple[str, str]] = {
    "ANTALYA": ("7", "Antalya"),
    "BURDUR": ("15", "Burdur"),
    "ISPARTA": ("32", "Isparta"),
}

# AFAD katalog <select name="eventType"> -> '2' = Earthquake (Patlatma vb. hariç)
AFAD_EVENT_TYPE_EARTHQUAKE = "2"

# AFAD dijital kataloğu TR61 için 1990 itibarıyla kayıt içerir
DEFAULT_AFAD_CATALOG_START_YEAR = 1990

_OFFSHORE_PREFIX_RE = re.compile(
    r"(?:^|\b)(?:akdeniz|ege\s+denizi|karadeniz|marmara\s+denizi|mediterranean|aegean|black\s+sea)\b",
    re.IGNORECASE,
)
_DISTANCE_PREFIX_RE = re.compile(r"^\s*\[\s*\d+(?:[.,]\d+)?\s*km\s*\]\s*", re.IGNORECASE)
_GULF_RE = re.compile(r"\bk[oö]rfez[iı]?\b", re.IGNORECASE)


def is_afad_sea_location(location: str) -> bool:
    """
    AFAD katalog konum metninin deniz / açık deniz (offshore) kaydı olup olmadığını saptar.
    Not: İç göller ('Burdur Gölü - [3.32 km] Merkez (Burdur)', 'Salda Gölü - [2.53 km] Yeşilova (Burdur)',
    'Eğirdir Gölü' vb.) deniz değildir; karasal TR61 ilçelerine eşlenir.
    """
    if not isinstance(location, str) or not location.strip():
        return True
    text = location.strip()
    head = re.sub(r"\([^()]*\)\s*$", "", text).strip()
    if _OFFSHORE_PREFIX_RE.search(head) or _GULF_RE.search(head):
        return True
    return False


def _clean_afad_location_for_parsing(location: str) -> str:
    """'Burdur Gölü - [03.32 km] Merkez (Burdur)' -> 'Merkez (Burdur)' biçimine sadeleştirir."""
    text = (location or "").strip()
    if " - " in text:
        tail = text.split(" - ")[-1].strip()
        tail = _DISTANCE_PREFIX_RE.sub("", tail).strip()
        if tail:
            return tail
    return _DISTANCE_PREFIX_RE.sub("", text).strip()


def _safe_float(val: Any) -> float | None:
    s = str(val or "").strip()
    if not s or s in ("-.-", "-", "null", "None"):
        return None
    try:
        num = float(s.replace(",", "."))
        return num if math.isfinite(num) else None
    except ValueError:
        return None


def _parse_afad_catalog_datetime(raw: str, assumed_tz: str = "UTC") -> datetime | None:
    """AFAD katalog CSV tarih alanını ISO UTC datetime nesnesine çevirir."""
    text = (raw or "").strip()
    if not text:
        return None
    tz_info = timezone.utc if assumed_tz.upper() == "UTC" else TRT_OFFSET
    # Örn. "31.12.2020 11:28:53", "31-12-2020 11:28:53", "2020-12-31 11:28:53", "2020-12-31T11:28:53"
    cleaned = text.replace("T", " ").replace("Z", "").strip()
    cleaned = re.sub(r"(\d{2}:\d{2}:\d{2})\.\d+", r"\1", cleaned)
    for fmt in ("%d.%m.%Y %H:%M:%S", "%d-%m-%Y %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y.%m.%d %H:%M:%S"):
        try:
            dt = datetime.strptime(cleaned, fmt).replace(tzinfo=tz_info)
            return dt.astimezone(timezone.utc)
        except ValueError:
            continue
    return None


def _pick_csv_col(row: dict[str, str], *candidates: str) -> str:
    for key in candidates:
        if key in row and row[key] is not None:
            return str(row[key]).strip()
    lower_map = {k.strip().lower(): v for k, v in row.items() if k}
    for key in candidates:
        val = lower_map.get(key.lower())
        if val is not None:
            return str(val).strip()
    return ""


def parse_afad_catalog_csv(
    csv_text: str,
    produced_at: str,
    *,
    allowed_provinces: frozenset[str] | set[str] | None = None,
    assumed_tz: str = "UTC",
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """
    AFAD Deprem Kataloğu CSV çıktısını ortak Ajan 1 kayıt şemasına dönüştürür.

    Dönüş: (records, stats)
      stats: toplam_satir, deniz_elendi, bolge_disi_elendi, gecersiz_elendi, kabul_edilen
    """
    # Döngüsel içe aktarmayı önlemek için yerel içe aktarma
    from ajan1_arsiv import enrich_district_fields, parse_archive_location  # noqa: E402

    stats = {
        "toplam_satir": 0,
        "deniz_elendi": 0,
        "bolge_disi_elendi": 0,
        "gecersiz_elendi": 0,
        "kabul_edilen": 0,
    }
    if not csv_text or not csv_text.strip():
        return [], stats

    cleaned_text = csv_text.lstrip("\ufeff")
    reader = csv.DictReader(io.StringIO(cleaned_text))
    records: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for row in reader:
        if not isinstance(row, dict):
            continue
        date_s = _pick_csv_col(row, "Date", "Tarih", "Date(UTC)", "Date(TS)")
        loc_s = _pick_csv_col(row, "Location", "Yer")
        if not date_s and not loc_s:
            continue
        stats["toplam_satir"] += 1

        if is_afad_sea_location(loc_s):
            stats["deniz_elendi"] += 1
            continue

        loc = parse_archive_location(
            _clean_afad_location_for_parsing(loc_s),
            allowed_provinces=allowed_provinces,
        )
        if not loc:
            stats["bolge_disi_elendi"] += 1
            continue
        il_raw, ilce, il_key = loc

        dt_utc_obj = _parse_afad_catalog_datetime(date_s, assumed_tz=assumed_tz)
        lat = _safe_float(_pick_csv_col(row, "Latitude", "Enlem"))
        lon = _safe_float(_pick_csv_col(row, "Longitude", "Boylam"))
        depth = _safe_float(_pick_csv_col(row, "Depth", "Derinlik"))
        mag = _safe_float(_pick_csv_col(row, "Magnitude", "Büyüklük", "Buyukluk"))
        mag_type = _pick_csv_col(row, "Type", "Tip") or "ML"
        ev_id = _pick_csv_col(row, "EventID", "EventId", "OlayId", "ID")

        if dt_utc_obj is None or None in (lat, lon, depth, mag):
            stats["gecersiz_elendi"] += 1
            continue
        if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
            stats["gecersiz_elendi"] += 1
            continue
        if not (0.0 <= depth <= 1000.0 and -10.0 <= mag <= 10.0):
            stats["gecersiz_elendi"] += 1
            continue

        dt_utc = dt_utc_obj.strftime("%Y-%m-%dT%H:%M:%SZ")
        rec_id = f"AFAD-{ev_id}" if ev_id else f"AFAD-{dt_utc_obj.strftime('%Y%m%d%H%M%S')}"
        if rec_id in seen_ids:
            continue
        seen_ids.add(rec_id)

        records.append(
            enrich_district_fields(
                {
                    "kayit_id": rec_id,
                    "olay_zamani": dt_utc,
                    "tarih_saat": dt_utc,
                    "enlem": lat,
                    "boylam": lon,
                    "derinlik_km": depth,
                    "buyukluk": mag,
                    "buyukluk_turu": mag_type,
                    "il": il_raw,
                    "ilce": ilce,
                    "il_anahtari": il_key,
                    "konum": loc_s,
                    "yer": loc_s,
                    "kaynak": "afad",
                    "uretim_zamani": produced_at,
                    "eksik_alanlar": [],
                }
            )
        )

    stats["kabul_edilen"] = len(records)
    return records, stats


def _events_to_afad_csv(events: list[dict[str, Any]]) -> str:
    """AFAD katalog `GetEventsByFilter` JSON olay listesini UTC CSV metnine dönüştürür."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Date", "Longitude", "Latitude", "Depth", "Rms", "Type", "Magnitude", "Location", "EventID"])
    for ev in events:
        if not isinstance(ev, dict):
            continue
        raw_dt = str(ev.get("eventDate") or "").strip().replace("T", " ").replace("Z", "")
        raw_dt = re.sub(r"(\d{2}:\d{2}:\d{2})\.\d+", r"\1", raw_dt)
        # ISO "YYYY-MM-DD HH:MM:SS" -> "DD.MM.YYYY HH:MM:SS" (CSV formatıyla birebir aynı)
        try:
            dt_obj = datetime.strptime(raw_dt, "%Y-%m-%d %H:%M:%S")
            date_str = dt_obj.strftime("%d.%m.%Y %H:%M:%S")
        except ValueError:
            date_str = raw_dt
        writer.writerow([
            date_str,
            ev.get("longitude", ""),
            ev.get("latitude", ""),
            ev.get("depth", ""),
            ev.get("rms", ""),
            ev.get("magnitudeType") or "ML",
            ev.get("magnitude", ""),
            ev.get("location") or "",
            ev.get("eaeventId") or ev.get("refId") or ev.get("id") or "",
        ])
    return buf.getvalue()


def _fetch_year_via_catalog_pagination(
    page: Any,
    prov_code: str,
    y_start: str,
    y_end: str,
    *,
    page_size: int = 20,
    page_wait_sec: float = 0.2,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> str:
    """
    Playwright oturumu içinde AFAD Deprem Kataloğu'nun sayfalı `GetEventsByFilter`
    uç noktasından (Take=20, UTC) ilgili il ve yılın tüm depremlerini çeker.
    """
    all_events: list[dict[str, Any]] = []
    skip = 0
    total: int | None = None
    iso_from = y_start if y_start.endswith("Z") else f"{y_start}.000Z"
    iso_to = y_end if y_end.endswith("Z") else f"{y_end}.000Z"

    while total is None or skip < total:
        res = page.evaluate(
            """async ([isoFrom, isoTo, provCode, evType, skipVal, takeVal]) => {
                const body = {
                    EventSearchFilterList: [
                        {FilterType: 8, Value: isoFrom},
                        {FilterType: 9, Value: isoTo},
                        {FilterType: 13, Value: evType},
                        {FilterType: 19, Value: "Türkiye"},
                        {FilterType: 14, Value: provCode}
                    ],
                    SortDescriptor: {field: "eventDate", dir: "desc"},
                    Skip: skipVal,
                    Take: takeVal,
                    SearchValue: ""
                };
                const r = await fetch("/EventData/GetEventsByFilter", {
                    method: "POST",
                    headers: {"Content-Type": "application/json"},
                    body: JSON.stringify(body)
                });
                return {status: r.status, data: r.ok ? await r.json() : null};
            }""",
            [iso_from, iso_to, str(prov_code), AFAD_EVENT_TYPE_EARTHQUAKE, skip, page_size],
        )
        status = int(res.get("status") or 0)
        if status == 429:
            sleep_fn(15.0)
            continue
        if status != 200 or not isinstance(res.get("data"), dict):
            raise RuntimeError(f"GetEventsByFilter sayfalı çekim HTTP {status} (skip={skip})")
        data = res["data"]
        if total is None:
            total = int(data.get("totalCount") or 0)
        batch = data.get("eventList") or []
        if not batch:
            break
        all_events.extend(batch)
        skip += len(batch)
        if skip < total and page_wait_sec > 0:
            sleep_fn(page_wait_sec)

    if not all_events:
        return ""
    return _events_to_afad_csv(all_events)


def _detect_table_timezone(page: Any) -> str:
    """Katalog tablosundaki tarih sütunu başlığından aktif saat dilimini ('UTC' veya 'TRT') okur."""
    try:
        headers = page.evaluate(
            "() => Array.from(document.querySelectorAll('table th')).map(th => th.innerText.trim())"
        )
        for h in headers or []:
            low = str(h).lower()
            if "utc" in low:
                return "UTC"
            if "ts" in low or "tsi" in low or "tsİ" in low:
                return "TRT"
    except Exception:
        pass
    return "TRT"


def _setup_catalog_page(page: Any, *, wait_sec: float, sleep_fn: Callable[[float], None]) -> tuple[int, str]:
    """Katalog sayfasını açar, Türkiye + Earthquake + UTC ayarlarını yapar; (http_status, tz) döner."""
    resp = page.goto(AFAD_CATALOG_URL, wait_until="domcontentloaded", timeout=45000)
    page.wait_for_selector('select[name="country"]', timeout=25000)
    if wait_sec > 0:
        sleep_fn(min(wait_sec, 1.5))

    status_code = resp.status if resp else 0
    if status_code != 200:
        return status_code, "UTC"

    # Çerez bildirimini kapat (varsa)
    accept_btn = page.locator("button:has-text('Accept')")
    if accept_btn.count() > 0:
        try:
            accept_btn.first.click(timeout=2000)
        except Exception:
            pass

    # Ülke: Türkiye (il seçimini etkinleştirir)
    page.select_option('select[name="country"]', value="Türkiye")
    sleep_fn(0.3)

    # Varsayılan harita sınır kutusunu temizle ki il filtresi tam çalışsın
    for btn in page.locator("button.clear").all():
        try:
            btn.click(timeout=1000)
        except Exception:
            pass

    # Yalnızca deprem (Earthquake) olay tipi
    try:
        page.select_option('select[name="eventType"]', value=AFAD_EVENT_TYPE_EARTHQUAKE)
    except Exception:
        pass

    # Filtre ve tablo saat dilimini UTC yap
    utc_btns = page.locator('button:text-is("UTC")')
    for idx in range(utc_btns.count()):
        try:
            utc_btns.nth(idx).click(timeout=2000)
        except Exception:
            pass
    sleep_fn(0.4)
    return status_code, _detect_table_timezone(page)


def _fetch_afad_catalog_playwright_session(
    provinces: list[str],
    start_year: int,
    end_year: int,
    *,
    end_date: date | None = None,
    wait_sec: float = 1.5,
    csv_cooldown_sec: float = 12.0,
    max_attempts: int = 5,
    raw_cache_dir: Path | None = None,
    resume_from_cache: bool = False,
    sleep_fn: Callable[[float], None] = time.sleep,
    progress_cb: Callable[[str], None] | None = None,
) -> tuple[int, list[dict[str, Any]], dict[str, Any], list[dict[str, Any]]]:
    """
    Playwright Chromium ile AFAD Deprem Kataloğu sayfasını açar, UTC moduna alır ve
    verilen iller için yıl yıl CSV indirip ayrıştırır.

    Dönüş: (exit_code, records, meta, traces)
      exit_code: 0 (tam başarı), 2 (kısmi başarı — bazı yıl/il başarısız), 1 (tam başarısız)
    """
    from playwright.sync_api import sync_playwright

    traces: list[dict[str, Any]] = []
    all_records: list[dict[str, Any]] = []
    agg_stats = {
        "toplam_satir": 0,
        "deniz_elendi": 0,
        "bolge_disi_elendi": 0,
        "gecersiz_elendi": 0,
        "kabul_edilen": 0,
    }
    failed_queries: list[str] = []
    completed_queries = 0
    total_queries = 0
    resolved_end = end_date or datetime.now(timezone.utc).date()
    allowed_set = frozenset(normalize_il_anahtari(p) for p in provinces)

    if raw_cache_dir is not None:
        raw_cache_dir.mkdir(parents=True, exist_ok=True)

    t_open0 = utc_now_iso()
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                context = browser.new_context(user_agent=USER_AGENT, accept_downloads=True)
                page = context.new_page()
                status_code, detected_tz = _setup_catalog_page(page, wait_sec=wait_sec, sleep_fn=sleep_fn)
                if status_code != 200:
                    t_open1 = utc_now_iso()
                    traces.append({
                        "tool": "playwright",
                        "command": f"chromium.goto('{AFAD_CATALOG_URL}') -> HTTP {status_code}",
                        "started_at": t_open0,
                        "finished_at": t_open1,
                        "exit_code": 1,
                    })
                    return (
                        1,
                        [],
                        {
                            "durum": "failed",
                            "hata": f"AFAD Deprem Kataloğu HTTP {status_code} yanıtı verdi.",
                            "saat_dilimi": "UTC",
                            "istatistik": agg_stats,
                            "basarili_sorgu": 0,
                            "basarisiz_sorgu": [],
                        },
                        traces,
                    )

                t_open1 = utc_now_iso()
                traces.append({
                    "tool": "playwright",
                    "command": (
                        f"chromium.goto('{AFAD_CATALOG_URL}') [ülke=Türkiye, olay=Earthquake, "
                        f"saat_dilimi={detected_tz}]"
                    ),
                    "started_at": t_open0,
                    "finished_at": t_open1,
                    "exit_code": 0,
                })

                # İl × yıl sorguları
                first_req = True
                last_csv_ts = 0.0
                csv_export_rate_limited = False
                for prov_key in sorted(allowed_set):
                    if prov_key not in AFAD_PROVINCE_CODES:
                        continue
                    prov_code, prov_name = AFAD_PROVINCE_CODES[prov_key]
                    page.select_option('select[name="province"]', value=prov_code)
                    sleep_fn(0.2)

                    for year in range(start_year, end_year + 1):
                        total_queries += 1
                        q_label = f"{prov_name} {year}"
                        cache_file = (
                            raw_cache_dir / f"{prov_key.lower()}_{year}.csv"
                            if raw_cache_dir is not None
                            else None
                        )
                        if resume_from_cache and cache_file is not None and cache_file.exists():
                            csv_text = cache_file.read_text(encoding="utf-8-sig")
                            completed_queries += 1
                            recs, st = parse_afad_catalog_csv(
                                csv_text,
                                utc_now_iso(),
                                allowed_provinces=allowed_set,
                                assumed_tz=detected_tz,
                            )
                            all_records.extend(recs)
                            for k in agg_stats:
                                agg_stats[k] += st[k]
                            if progress_cb:
                                progress_cb(
                                    f"[AFAD-KATALOG] {q_label} (önbellek): ham={st['toplam_satir']}, "
                                    f"deniz={st['deniz_elendi']}, kara={st['kabul_edilen']}"
                                )
                            continue

                        if not first_req and wait_sec > 0:
                            sleep_fn(wait_sec)
                        first_req = False

                        y_start = f"{year:04d}-01-01T00:00:00"
                        if year == resolved_end.year:
                            y_end = f"{resolved_end.isoformat()}T23:59:59"
                        else:
                            y_end = f"{year:04d}-12-31T23:59:59"

                        csv_text = ""
                        q_ok = False
                        last_err = ""
                        rate_limited = False

                        for attempt in range(1, max(1, max_attempts) + 1):
                            try:
                                if attempt > 1:
                                    if rate_limited:
                                        backoff = min(45.0, 15.0 * (attempt - 1))
                                        if progress_cb:
                                            progress_cb(
                                                f"[AFAD-KATALOG] {q_label} HTTP 429 hız sınırı; "
                                                f"{backoff:.0f} sn bekleniyor (deneme {attempt}/{max_attempts})..."
                                            )
                                        sleep_fn(backoff)
                                        rate_limited = False
                                    else:
                                        sleep_fn(max(2.0, wait_sec * attempt))
                                        status_code, detected_tz = _setup_catalog_page(
                                            page, wait_sec=wait_sec, sleep_fn=sleep_fn
                                        )
                                        page.select_option('select[name="province"]', value=prov_code)
                                        sleep_fn(0.3)

                                page.fill('input[name="dateFrom"]', y_start)
                                page.fill('input[name="dateTo"]', y_end)

                                # Filter isteğinin tamamlanmasını doğrudan XHR yanıtıyla bekle
                                filter_total = None
                                with page.expect_response(
                                    lambda r: "GetEventsByFilter" in r.url and "Excel" not in r.url,
                                    timeout=25000,
                                ) as resp_info:
                                    page.locator('button[type="submit"]:has-text("Filter")').click()
                                filter_resp = resp_info.value
                                if filter_resp.status == 429:
                                    rate_limited = True
                                    raise RuntimeError("GetEventsByFilter HTTP 429")
                                if filter_resp.status == 200:
                                    try:
                                        body_json = filter_resp.json()
                                        if isinstance(body_json, dict):
                                            if "totalCount" in body_json:
                                                filter_total = int(body_json["totalCount"])
                                            elif isinstance(body_json.get("eventList"), list):
                                                filter_total = len(body_json["eventList"])
                                    except Exception:
                                        pass

                                sleep_fn(0.3)
                                if filter_total == 0:
                                    csv_text = ""
                                    if cache_file is not None:
                                        cache_file.write_text("", encoding="utf-8")
                                    q_ok = True
                                    break

                                # DOM boşluk denetimi (fallback)
                                body_has_rows = page.evaluate(
                                    "() => { const trs = document.querySelectorAll('table tbody tr'); "
                                    "if (!trs.length) return false; "
                                    "const td = trs[0].querySelector('td'); "
                                    "return td ? td.colSpan <= 2 : false; }"
                                )
                                if not body_has_rows and (filter_total is None or filter_total == 0):
                                    csv_text = ""
                                    if cache_file is not None:
                                        cache_file.write_text("", encoding="utf-8")
                                    q_ok = True
                                    break

                                # Önce CSV düğmesini dene; GetEventsByFilterExcel 429 hız sınırına takılırsa
                                # aynı Playwright oturumunda sayfalı GetEventsByFilter (Take=20, UTC) ile eksiksiz al.
                                used_pagination = False
                                csv_btn = page.locator('button[aria-label="Download CSV"]')
                                if not csv_export_rate_limited and csv_btn.count() > 0 and not csv_btn.is_disabled():
                                    if last_csv_ts > 0 and csv_cooldown_sec > 0:
                                        elapsed = time.monotonic() - last_csv_ts
                                        if elapsed < csv_cooldown_sec:
                                            sleep_fn(csv_cooldown_sec - elapsed)
                                    last_csv_ts = time.monotonic()
                                    try:
                                        with page.expect_download(timeout=20000) as dl_info:
                                            with page.expect_response(
                                                lambda r: "GetEventsByFilterExcel" in r.url,
                                                timeout=15000,
                                            ) as xl_resp_info:
                                                csv_btn.click()
                                            xl_resp = xl_resp_info.value
                                            if xl_resp.status == 429:
                                                csv_export_rate_limited = True
                                                raise RuntimeError("GetEventsByFilterExcel HTTP 429")
                                            if xl_resp.status != 200:
                                                raise RuntimeError(f"GetEventsByFilterExcel HTTP {xl_resp.status}")
                                        dl = dl_info.value
                                        tmp_path = dl.path()
                                        if tmp_path is not None:
                                            csv_text = Path(tmp_path).read_text(encoding="utf-8-sig")
                                        else:
                                            save_target = (
                                                cache_file
                                                if cache_file is not None
                                                else Path.cwd() / f".afad_tmp_{prov_key.lower()}_{year}.csv"
                                            )
                                            dl.save_as(str(save_target))
                                            csv_text = save_target.read_text(encoding="utf-8-sig")
                                            if cache_file is None:
                                                save_target.unlink(missing_ok=True)
                                    except Exception as csv_exc:
                                        if "429" in str(csv_exc) or "Timeout" in type(csv_exc).__name__:
                                            csv_export_rate_limited = True
                                            used_pagination = True
                                            if progress_cb:
                                                progress_cb(
                                                    f"[AFAD-KATALOG] {q_label}: CSV düğmesi hız sınırında (429); "
                                                    "aynı Playwright oturumunda sayfalı katalog tablosuyla devam ediliyor."
                                                )
                                        else:
                                            raise
                                else:
                                    used_pagination = True

                                if used_pagination:
                                    csv_text = _fetch_year_via_catalog_pagination(
                                        page,
                                        prov_code,
                                        y_start,
                                        y_end,
                                        sleep_fn=sleep_fn,
                                    )
                                    detected_tz = "UTC"

                                if cache_file is not None:
                                    cache_file.write_text(csv_text, encoding="utf-8")
                                q_ok = True
                                break
                            except Exception as exc:
                                last_err = f"{type(exc).__name__}: {exc}"

                        t1 = utc_now_iso()
                        if q_ok:
                            completed_queries += 1
                            recs, st = parse_afad_catalog_csv(
                                csv_text,
                                t1,
                                allowed_provinces=allowed_set,
                                assumed_tz=detected_tz,
                            )
                            all_records.extend(recs)
                            for k in agg_stats:
                                agg_stats[k] += st[k]
                            if progress_cb:
                                progress_cb(
                                    f"[AFAD-KATALOG] {q_label}: ham={st['toplam_satir']}, "
                                    f"deniz={st['deniz_elendi']}, kara={st['kabul_edilen']}"
                                )
                        else:
                            failed_queries.append(f"{q_label}: {last_err}")
                            if progress_cb:
                                progress_cb(f"[AFAD-KATALOG] {q_label} HATA: {last_err}")

                t_done = utc_now_iso()
                traces.append({
                    "tool": "playwright",
                    "command": (
                        f"AFAD Deprem Kataloğu yıl yıl CSV çekimi ({start_year}-{end_year}, "
                        f"iller={','.join(sorted(allowed_set))}, saat_dilimi={detected_tz}, "
                        f"basarili={completed_queries}/{total_queries}, ham={agg_stats['toplam_satir']}, "
                        f"deniz_elendi={agg_stats['deniz_elendi']}, kara={len(all_records)})"
                    ),
                    "started_at": t_open1,
                    "finished_at": t_done,
                    "exit_code": 0 if not failed_queries else (2 if completed_queries > 0 else 1),
                })

                if completed_queries == 0 and total_queries > 0:
                    durum = "failed"
                    exit_code = 1
                elif failed_queries:
                    durum = "partial"
                    exit_code = 2
                else:
                    durum = "success"
                    exit_code = 0

                return (
                    exit_code,
                    all_records,
                    {
                        "durum": durum,
                        "hata": "; ".join(failed_queries[:5]) if failed_queries else "",
                        "saat_dilimi": detected_tz,
                        "yil_araligi": [start_year, end_year],
                        "istatistik": agg_stats,
                        "basarili_sorgu": completed_queries,
                        "toplam_sorgu": total_queries,
                        "basarisiz_sorgu": failed_queries,
                    },
                    traces,
                )
            finally:
                browser.close()
    except Exception as exc:
        t_err = utc_now_iso()
        err_msg = f"{type(exc).__name__}: {exc}"
        traces.append({
            "tool": "playwright",
            "command": f"AFAD Deprem Kataloğu oturumu başarısız: {err_msg}",
            "started_at": t_open0,
            "finished_at": t_err,
            "exit_code": 1,
        })
        return (
            1,
            all_records,
            {
                "durum": "failed",
                "hata": err_msg,
                "saat_dilimi": "UTC",
                "yil_araligi": [start_year, end_year],
                "istatistik": agg_stats,
                "basarili_sorgu": completed_queries,
                "toplam_sorgu": total_queries,
                "basarisiz_sorgu": failed_queries + [err_msg],
            },
            traces,
        )


def collect_afad_catalog_historical(
    provinces: frozenset[str] | set[str],
    *,
    start_year: int = DEFAULT_AFAD_CATALOG_START_YEAR,
    end_year: int | None = None,
    end_date: date | None = None,
    wait_sec: float = 1.5,
    csv_cooldown_sec: float = 12.0,
    max_attempts: int = 5,
    allow_issue57_exceptions: bool = True,
    robots_checker: Callable[[str, str], AccessDecision] = evaluate_robots,
    session_fetcher: Callable[..., tuple[int, list[dict[str, Any]], dict[str, Any], list[dict[str, Any]]]] | None = None,
    raw_cache_dir: Path | None = None,
    resume_from_cache: bool = False,
    sleep_fn: Callable[[float], None] = time.sleep,
    progress_cb: Callable[[str], None] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any], list[dict[str, Any]]]:
    """
    Robots.txt kapısını denetleyip AFAD Deprem Kataloğu tarihsel kayıtlarını yıl yıl toplar.
    Erişim engellenir veya katalog hata verirse çökmeden boş liste + durum özeti döner.
    """
    resolved_end_date = end_date or datetime.now(timezone.utc).date()
    resolved_end_year = end_year or resolved_end_date.year
    resolved_start_year = max(1900, min(start_year, resolved_end_year))

    traces: list[dict[str, Any]] = []
    t_rob0 = utc_now_iso()
    dec = robots_checker(AFAD_CATALOG_URL, USER_AGENT)
    t_rob1 = utc_now_iso()
    html_fallback_ok = allow_issue57_exceptions and _is_afad_issue57_html_fallback(dec)
    allowed = dec.status is AccessStatus.ALLOWED or html_fallback_ok
    traces.append({
        "tool": "robots-check",
        "command": (
            f"evaluate_robots('{AFAD_CATALOG_URL}') -> {dec.status.value}: {dec.reason}"
            + (" [Issue #57 @eofdred onayı: SPA HTML fallback]" if html_fallback_ok else "")
        ),
        "started_at": t_rob0,
        "finished_at": t_rob1,
        "exit_code": 0 if allowed else 1,
    })

    if not allowed:
        return (
            [],
            {
                "durum": "skipped_robots",
                "hata": f"robots.txt kararı '{dec.status.value}' ({dec.reason}); Kandilli ile devam edildi.",
                "saat_dilimi": "UTC",
                "yil_araligi": [resolved_start_year, resolved_end_year],
                "istatistik": {
                    "toplam_satir": 0,
                    "deniz_elendi": 0,
                    "bolge_disi_elendi": 0,
                    "gecersiz_elendi": 0,
                    "kabul_edilen": 0,
                },
                "basarili_sorgu": 0,
                "toplam_sorgu": 0,
                "basarisiz_sorgu": [],
            },
            traces,
        )

    fetcher = session_fetcher or _fetch_afad_catalog_playwright_session
    try:
        fetch_kwargs: dict[str, Any] = {
            "end_date": resolved_end_date,
            "wait_sec": wait_sec,
            "max_attempts": max_attempts,
            "raw_cache_dir": raw_cache_dir,
            "resume_from_cache": resume_from_cache,
            "sleep_fn": sleep_fn,
            "progress_cb": progress_cb,
        }
        if session_fetcher is None:
            fetch_kwargs["csv_cooldown_sec"] = csv_cooldown_sec
        _, records, meta, session_traces = fetcher(
            sorted(provinces),
            resolved_start_year,
            resolved_end_year,
            **fetch_kwargs,
        )
        traces.extend(session_traces)
        return records, meta, traces
    except Exception as exc:
        t_err = utc_now_iso()
        err_msg = f"{type(exc).__name__}: {exc}"
        traces.append({
            "tool": "playwright",
            "command": f"AFAD Deprem Kataloğu beklenmeyen hata (Kandilli ile devam): {err_msg}",
            "started_at": t_rob1,
            "finished_at": t_err,
            "exit_code": 1,
        })
        return (
            [],
            {
                "durum": "failed",
                "hata": err_msg,
                "saat_dilimi": "UTC",
                "yil_araligi": [resolved_start_year, resolved_end_year],
                "istatistik": {
                    "toplam_satir": 0,
                    "deniz_elendi": 0,
                    "bolge_disi_elendi": 0,
                    "gecersiz_elendi": 0,
                    "kabul_edilen": 0,
                },
                "basarili_sorgu": 0,
                "toplam_sorgu": 0,
                "basarisiz_sorgu": [err_msg],
            },
            traces,
        )
