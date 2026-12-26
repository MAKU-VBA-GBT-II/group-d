#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Ajan 1 — Bölgesel Tarihsel Deprem Arşivi Toplayıcı (TR61: Antalya, Isparta, Burdur)
Şirket: EMİN SİGORTA (Grup D)
Ders: VBA II / Güncel Bilişim Teknolojileri II

Kaynaklar (tamamı herkese açık, oturum/parola/CAPTCHA gerektirmez, akademik kullanım onaylı):
1. Boğaziçi Üniversitesi KRDAE-BDTİM (Kandilli Rasathanesi) Deprem Veritabanı (zeqdb):
   http://www.koeri.boun.edu.tr/sismo/zeqdb/submitRecSearchT.asp (1900'den günümüze tarihsel arşiv, UTC)
2. Boğaziçi Üniversitesi KRDAE-BDTİM Kandilli Son Depremler Bülteni:
   http://www.koeri.boun.edu.tr/scripts/lst0.asp (güncel canlı kayıtlar, TRT -> UTC)
3. AFAD Deprem API v2 (son 1000 kayıt havuzu):
   https://servisnet.afad.gov.tr/apigateway/deprem/apiv2/event/filter (güncel canlı kayıtlar, UTC)

Özellikler:
- Yalnızca hedef bölgedeki (ör. TR61: ANTALYA, ISPARTA, BURDUR) açıkça il adı belirtilmiş kayıtları alır;
  deniz veya komşu il kayıtlarında koordinattan il/ilçe uydurmaz.
- 50.000 satırlık KOERI sorgu tavanına yaklaşan zaman pencerelerini otomatik ikiye bölerek veri kaybını önler.
- Fail-closed robots.txt kapısı (Issue #57 onaylı Kandilli 404 ve AFAD HTML fallback kurallarıyla uyumlu).
- Çıktıları hem ortak Ajan 1 task_result JSON zarfı, hem Excel uyumlu UTF-8-SIG CSV, hem de özet JSON olarak üretir.
"""

from __future__ import annotations

import argparse
import bisect
import csv
import json
import math
import re
import sys
import time
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

import requests

_SRC_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _SRC_DIR.parent
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from ajan1_afad_katalog import (  # noqa: E402
    AFAD_CATALOG_URL,
    DEFAULT_AFAD_CATALOG_START_YEAR,
    collect_afad_catalog_historical,
)
from ajan1_sources.base import AccessDecision, AccessStatus, evaluate_robots  # noqa: E402
from ajan1_tehlike import (  # noqa: E402
    HAZARD_FIELD_UNITS,
    TR61_DISTRICT_CATALOG,
    bounded_efehr_fetcher,
    collect_tr61_hazard_and_faults,
    hazard_needs_refresh,
    load_cached_tr61_hazard,
    merge_earthquake_stats_into_hazard,
    resolve_tr61_district,
    write_hazard_csv,
)
from ajan1_toplayici import (  # noqa: E402
    AFAD_URL,
    DEFAULT_MAX_RED_TUR,
    KANDILLI_URL,
    TURKEY_PROVINCES,
    USER_AGENT,
    _build_invalid_red_result,
    _fetch_kandilli_http,
    _is_afad_issue57_html_fallback,
    _is_kandilli_issue57_404,
    _evaluate_red_context,
    build_task_result,
    load_rejection_envelope,
    normalize_il_anahtari,
    parse_kandilli_text,
    relative_data_ref,
    utc_now_iso,
)

KOERI_ZEQDB_URL = "http://www.koeri.boun.edu.tr/sismo/zeqdb/submitRecSearchT.asp"
AFAD_APIV2_URL = "https://servisnet.afad.gov.tr/apigateway/deprem/apiv2/event/filter"

# Çapraz kaynak tekilleştirme eşikleri (#121: 20+ tarihsel deprem karşılaştırmasıyla doğrulandı)
# 1990-2004 dönemi sismograf zaman/konum belirsizliği (ör. 1991-04-14 Δt=30 sn, 1990/1992 tam derece yuvarlaması)
# ve 2005-2026 ağ konumu farkları (0.25°-0.50° bandında 193 ortak olay) nedeniyle ±0.50° (2005 öncesi ±30 sn) uygulanır.
DEFAULT_DEDUP_TIME_SEC = 15.0
HISTORICAL_DEDUP_TIME_SEC = 30.0
HISTORICAL_DEDUP_CUTOFF_YEAR = 2005
DEFAULT_DEDUP_COORD_DEG = 0.50

# KOERI zeqdb tek sorguda 50.000 satır sınırı koyar; 45.000 üstü gelirse pencere ikiye bölünür.
ZEQDB_SPLIT_THRESHOLD = 45000

REGION_DEFINITIONS: dict[str, dict[str, Any]] = {
    "TR61": {
        "kod": "TR61",
        "ad": "TR61 — Batı Akdeniz (Antalya, Isparta, Burdur)",
        "iller": frozenset({"ANTALYA", "ISPARTA", "BURDUR"}),
        "il_adlari": {
            "ANTALYA": "Antalya",
            "ISPARTA": "Isparta",
            "BURDUR": "Burdur",
        },
        # Antalya, Isparta ve Burdur'un tamamını tampon payıyla kapsayan sorgu kutusu
        "bbox": (35.80, 38.70, 29.00, 32.80),  # (min_lat, max_lat, min_lon, max_lon)
    },
}

DEFAULT_ARCHIVE_WINDOWS: tuple[tuple[date, date], ...] = (
    (date(1900, 1, 1), date(1999, 12, 31)),
    (date(2000, 1, 1), date(2009, 12, 31)),
    (date(2010, 1, 1), date(2015, 12, 31)),
    (date(2016, 1, 1), date(2020, 12, 31)),
    (date(2021, 1, 1), date(2023, 12, 31)),
)

_DISTANCE_SUFFIX_RE = re.compile(r"\s*\[[^\]]*\]\s*$")
_ROW_PREFIX_RE = re.compile(r"^\d{6}\t")

CSV_COLUMNS = [
    "kayit_id",
    "olay_zamani",
    "enlem",
    "boylam",
    "derinlik_km",
    "buyukluk",
    "buyukluk_turu",
    "il",
    "ilce",
    "ilce_anahtari",
    "resmi_ilce_eslesti",
    "il_anahtari",
    "konum",
    "kaynak",
    "uretim_zamani",
]


def _resolve_district_for_record(
    il_key: str,
    raw_ilce: str,
    *,
    trailing_hyphen_merkez: bool = False,
) -> tuple[str, str, bool]:
    if il_key in REGION_DEFINITIONS["TR61"]["iller"]:
        return resolve_tr61_district(il_key, raw_ilce, trailing_hyphen_merkez=trailing_hyphen_merkez)
    ilce_clean = (raw_ilce or "").strip() or "Merkez"
    return ilce_clean, normalize_il_anahtari(ilce_clean), True


def enrich_district_fields(record: dict[str, Any]) -> dict[str, Any]:
    """Kayıtta ilce, ilce_anahtari ve resmi_ilce_eslesti alanlarını TR61 43-ilçe kataloğuna göre tutarlılaştırır."""
    rec = dict(record)
    il_key = normalize_il_anahtari(str(rec.get("il_anahtari") or rec.get("il") or ""))
    konum = str(rec.get("konum") or rec.get("yer") or "")
    cleaned_konum = _DISTANCE_SUFFIX_RE.sub("", konum.strip()).strip()
    m = re.match(r"^(.*?)\s*\(([^()]+)\)\s*$", cleaned_konum)
    trailing_hyphen = bool(m and m.group(1).strip().endswith("-"))

    ilce_display, ilce_key, matched = _resolve_district_for_record(
        il_key,
        str(rec.get("ilce") or ""),
        trailing_hyphen_merkez=trailing_hyphen,
    )
    rec["ilce"] = ilce_display
    rec["ilce_anahtari"] = ilce_key
    rec["resmi_ilce_eslesti"] = matched
    if il_key in REGION_DEFINITIONS["TR61"]["il_adlari"]:
        rec["il"] = REGION_DEFINITIONS["TR61"]["il_adlari"][il_key]
    rec["il_anahtari"] = il_key
    return rec


def parse_archive_location(
    yer: str,
    allowed_provinces: frozenset[str] | set[str] | None = None,
) -> tuple[str, str, str] | None:
    """
    KOERI zeqdb yer metnini ayrıştırır ve TR61 illerinde 43 resmi ilçeye normalleştirir:
    - 'GUNEY-YESILOVA (BURDUR) [North East  2.7 km]' -> ('Burdur', 'Yeşilova', 'BURDUR')
    - 'YAYLABELI-(BURDUR) [South 1.2 km]'            -> ('Burdur', 'Merkez', 'BURDUR')
    - 'HALICILAR- (BURDUR) [South 0.7 km]'           -> ('Burdur', 'Merkez', 'BURDUR')
    - 'BURDUR [North 3.0 km]'                        -> ('Burdur', 'Merkez', 'BURDUR')
    Deniz ('AKDENIZ') veya hedef dışı il kayıtlarında None döner; koordinattan il/ilçe uydurmaz.
    """
    if not isinstance(yer, str) or not yer.strip():
        return None
    cleaned = _DISTANCE_SUFFIX_RE.sub("", yer.strip()).strip()
    if not cleaned:
        return None

    valid_provinces = allowed_provinces if allowed_provinces is not None else TURKEY_PROVINCES

    def _canonical_il(il_raw: str, il_key: str) -> str:
        return REGION_DEFINITIONS["TR61"]["il_adlari"].get(il_key, il_raw)

    m = re.match(r"^(.*?)\s*\(([^()]+)\)\s*$", cleaned)
    if m:
        sol, il_raw = m.group(1).strip(), m.group(2).strip()
        il_key = normalize_il_anahtari(il_raw)
        if il_key not in valid_provinces:
            return None
        trailing_hyphen = sol.endswith("-")
        parts = [p.strip() for p in sol.split("-") if p.strip()]
        raw_ilce = parts[-1] if parts else "Merkez"
        ilce_display, _, _ = _resolve_district_for_record(
            il_key,
            raw_ilce,
            trailing_hyphen_merkez=trailing_hyphen,
        )
        return _canonical_il(il_raw, il_key), ilce_display, il_key

    # Parantezsiz eski arşiv satırları: ör. "BURDUR" veya "ANTALYA" (il adı açıkça yazılıysa)
    bare_key = normalize_il_anahtari(cleaned)
    if bare_key in valid_provinces:
        ilce_display, _, _ = _resolve_district_for_record(bare_key, "Merkez")
        return _canonical_il(cleaned, bare_key), ilce_display, bare_key

    # "ANTALYA-MERKEZ" veya "ELMALI-ANTALYA" gibi sonu tireyle il adı taşıyan nadir eski kayıtlar
    if "-" in cleaned:
        parts = [p.strip() for p in cleaned.split("-") if p.strip()]
        if len(parts) >= 2:
            tail_key = normalize_il_anahtari(parts[-1])
            if tail_key in valid_provinces:
                ilce_display, _, _ = _resolve_district_for_record(tail_key, parts[-2])
                return _canonical_il(parts[-1], tail_key), ilce_display, tail_key

    return None


def _safe_float(val: str) -> float | None:
    s = (val or "").strip()
    if not s or s in ("-.-", "-", "null", "None"):
        return None
    try:
        num = float(s.replace(",", "."))
        return num if math.isfinite(num) else None
    except ValueError:
        return None


def _pick_zeqdb_magnitude(cols: list[str]) -> tuple[float, str] | None:
    """
    KOERI zeqdb sütunları:
      [7]=xM, [8]=MD, [9]=ML, [10]=Mw, [11]=Ms, [12]=Mb
    Öncelikli büyüklük türünü belirler; geçerli pozitif/sonlu değer yoksa None döner.
    """
    xm = _safe_float(cols[7]) if len(cols) > 7 else None
    typed: list[tuple[str, float | None]] = [
        ("Mw", _safe_float(cols[10]) if len(cols) > 10 else None),
        ("ML", _safe_float(cols[9]) if len(cols) > 9 else None),
        ("MD", _safe_float(cols[8]) if len(cols) > 8 else None),
        ("Ms", _safe_float(cols[11]) if len(cols) > 11 else None),
        ("Mb", _safe_float(cols[12]) if len(cols) > 12 else None),
    ]
    if xm is not None and xm > 0:
        for mag_type, val in typed:
            if val is not None and val > 0 and abs(val - xm) < 1e-6:
                return xm, mag_type
        for mag_type, val in typed:
            if val is not None and val > 0:
                return xm, mag_type
        return xm, "xM"

    for mag_type, val in typed:
        if val is not None and val > 0:
            return val, mag_type
    return None


def parse_zeqdb_html(
    html_text: str,
    produced_at: str,
    allowed_provinces: frozenset[str] | set[str] | None = None,
    *,
    earthquake_only: bool = True,
) -> tuple[list[dict[str, Any]], int]:
    """
    KOERI zeqdb HTML çıktısını ayrıştırır.
    Dönüş: (bölgeye_uyan_kayıtlar, toplam_ham_satır_sayısı)
    Not: KOERI zeqdb zamanları UTC'dir (USGS ile doğrulandı).
    """
    parts = re.split(r"<br\s*/?>", html_text, flags=re.I)
    total_raw_rows = 0
    records: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for raw_line in parts:
        line = raw_line.strip()
        if not _ROW_PREFIX_RE.match(line):
            continue
        total_raw_rows += 1
        cols = line.split("\t")
        if len(cols) < 15:
            continue

        deprem_kodu = cols[1].strip()
        date_s = cols[2].strip()
        time_s = cols[3].strip()
        lat = _safe_float(cols[4])
        lon = _safe_float(cols[5])
        depth = _safe_float(cols[6])
        tip = cols[13].strip()
        yer = re.sub(r"<[^>]+>", "", cols[14]).strip()

        # Patlatma (Sm) vb. deprem dışı kayıtları istenirse ele
        if earthquake_only and tip and tip.lower() not in ("ke", "eq", "deprem"):
            continue

        loc = parse_archive_location(yer, allowed_provinces=allowed_provinces)
        if not loc:
            continue
        il_raw, ilce, il_key = loc

        mag_pair = _pick_zeqdb_magnitude(cols)
        if mag_pair is None or lat is None or lon is None or depth is None:
            continue
        buyukluk, buyukluk_turu = mag_pair

        if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
            continue
        if not (0.0 <= depth <= 1000.0 and -10.0 <= buyukluk <= 10.0):
            continue

        # Zaman formatı: YYYY.MM.DD ve HH:MM:SS.ff (UTC)
        time_base = time_s.split(".")[0].strip()
        try:
            dt_utc_obj = datetime.strptime(f"{date_s} {time_base}", "%Y.%m.%d %H:%M:%S").replace(
                tzinfo=timezone.utc
            )
        except ValueError:
            continue

        dt_utc = dt_utc_obj.strftime("%Y-%m-%dT%H:%M:%SZ")
        rec_id = f"KOERI-ZEQDB-{deprem_kodu}" if deprem_kodu else f"KOERI-ZEQDB-{dt_utc_obj.strftime('%Y%m%d%H%M%S')}"
        if rec_id in seen_ids:
            continue
        seen_ids.add(rec_id)

        records.append(enrich_district_fields({
            "kayit_id": rec_id,
            "olay_zamani": dt_utc,
            "tarih_saat": dt_utc,
            "enlem": lat,
            "boylam": lon,
            "derinlik_km": depth,
            "buyukluk": buyukluk,
            "buyukluk_turu": buyukluk_turu,
            "il": il_raw,
            "ilce": ilce,
            "il_anahtari": il_key,
            "konum": yer,
            "yer": yer,
            "kaynak": "kandilli",
            "uretim_zamani": produced_at,
            "eksik_alanlar": [],
        }))

    return records, total_raw_rows


def parse_afad_apiv2_items(
    items: list[dict[str, Any]],
    produced_at: str,
    allowed_provinces: frozenset[str] | set[str] | None = None,
) -> list[dict[str, Any]]:
    """AFAD APIv2 JSON event listesini ortak Ajan 1 kayıt şemasına dönüştürür."""
    valid_provinces = allowed_provinces if allowed_provinces is not None else TURKEY_PROVINCES
    records: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for item in items:
        if not isinstance(item, dict):
            continue
        prov_raw = str(item.get("province") or "").strip()
        if not prov_raw:
            continue
        il_key = normalize_il_anahtari(prov_raw)
        if il_key not in valid_provinces:
            continue

        district_raw = str(item.get("district") or "").strip() or "Merkez"
        lat = _safe_float(str(item.get("latitude", "")))
        lon = _safe_float(str(item.get("longitude", "")))
        depth = _safe_float(str(item.get("depth", "")))
        mag = _safe_float(str(item.get("magnitude", "")))
        if None in (lat, lon, depth, mag):
            continue
        if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
            continue
        if not (0.0 <= depth <= 1000.0 and -10.0 <= mag <= 10.0):
            continue

        raw_date = str(item.get("date") or "").strip()
        try:
            dt_base = raw_date.replace("Z", "").split(".")[0]
            dt_utc_obj = datetime.strptime(dt_base, "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        dt_utc = dt_utc_obj.strftime("%Y-%m-%dT%H:%M:%SZ")

        ev_id = str(item.get("eventID") or "").strip()
        rec_id = f"AFAD-{ev_id}" if ev_id else f"AFAD-{dt_utc_obj.strftime('%Y%m%d%H%M%S')}"
        if rec_id in seen_ids:
            continue
        seen_ids.add(rec_id)

        yer = str(item.get("location") or f"{district_raw} ({prov_raw})").strip()
        records.append(enrich_district_fields({
            "kayit_id": rec_id,
            "olay_zamani": dt_utc,
            "tarih_saat": dt_utc,
            "enlem": lat,
            "boylam": lon,
            "derinlik_km": depth,
            "buyukluk": mag,
            "buyukluk_turu": str(item.get("type") or "ML").strip(),
            "il": prov_raw,
            "ilce": district_raw,
            "il_anahtari": il_key,
            "konum": yer,
            "yer": yer,
            "kaynak": "afad",
            "uretim_zamani": produced_at,
            "eksik_alanlar": [],
        }))
    return records


def _fetch_zeqdb_http(
    start_date: date,
    end_date: date,
    bbox: tuple[float, float, float, float],
    tip: str = "Deprem",
    timeout: int = 90,
) -> tuple[int, str, str]:
    min_lat, max_lat, min_lon, max_lon = bbox
    params = {
        "bYear": f"{start_date.year:04d}",
        "bMont": f"{start_date.month:02d}",
        "bDay": f"{start_date.day:02d}",
        "eYear": f"{end_date.year:04d}",
        "eMont": f"{end_date.month:02d}",
        "eDay": f"{end_date.day:02d}",
        "EnMin": f"{min_lat:.2f}",
        "EnMax": f"{max_lat:.2f}",
        "BoyMin": f"{min_lon:.2f}",
        "BoyMax": f"{max_lon:.2f}",
        "MAGMin": "0.0",
        "MAGMax": "9.0",
        "DerMin": "0",
        "DerMax": "500",
        "Tip": tip,
        "ofName": f"tr61_{start_date.strftime('%Y%m%d')}_{end_date.strftime('%Y%m%d')}.txt",
    }
    resp = requests.get(
        KOERI_ZEQDB_URL,
        params=params,
        headers={"User-Agent": USER_AGENT},
        timeout=timeout,
    )
    resp.encoding = "windows-1254"
    if resp.status_code == 200:
        return 0, resp.text, ""
    return 1, "", f"HTTP {resp.status_code}"


def _fetch_afad_apiv2_http(limit: int = 1000, timeout: int = 30) -> tuple[int, list[dict[str, Any]], str]:
    resp = requests.get(
        AFAD_APIV2_URL,
        params={"limit": str(limit), "format": "json"},
        headers={"User-Agent": USER_AGENT},
        timeout=timeout,
    )
    if resp.status_code != 200:
        return 1, [], f"HTTP {resp.status_code}"
    data = resp.json()
    if not isinstance(data, list):
        return 1, [], "AFAD APIv2 beklenmeyen JSON gövdesi döndürdü."
    return 0, data, ""


def build_date_windows(start_date: date, end_date: date) -> list[tuple[date, date]]:
    """Verilen başlangıç-bitiş tarih aralığını KOERI zeqdb için güvenli pencerelere böler."""
    if start_date > end_date:
        return []
    windows: list[tuple[date, date]] = []
    preset = list(DEFAULT_ARCHIVE_WINDOWS)
    if end_date >= date(2024, 1, 1):
        preset.append((date(2024, 1, 1), end_date))

    for w_start, w_end in preset:
        lo = max(start_date, w_start)
        hi = min(end_date, w_end)
        if lo <= hi:
            windows.append((lo, hi))
    if not windows:
        windows.append((start_date, end_date))
    return windows


def _event_ts(rec: dict[str, Any]) -> float:
    return datetime.fromisoformat(rec["olay_zamani"][:-1] + "+00:00").timestamp()


def _dedup_single_source(
    records: list[dict[str, Any]],
    *,
    same_source_time_sec: float = 2.0,
    coord_window_deg: float = DEFAULT_DEDUP_COORD_DEG,
) -> list[dict[str, Any]]:
    """Tek bir kaynak içindeki (ör. zeqdb + lst0 veya katalog + APIv2) tekrarlı kayıtları eler."""
    by_id: dict[str, dict[str, Any]] = {}
    for rec in sorted(records, key=lambda r: (r["olay_zamani"], r["kayit_id"]), reverse=True):
        by_id.setdefault(rec["kayit_id"], rec)

    unique: list[dict[str, Any]] = []
    indexed: list[tuple[float, float, float]] = []
    for rec in sorted(by_id.values(), key=lambda r: (r["olay_zamani"], r["kayit_id"]), reverse=True):
        ts = _event_ts(rec)
        lat = float(rec["enlem"])
        lon = float(rec["boylam"])
        is_dup = False
        for prev_ts, prev_lat, prev_lon in reversed(indexed):
            if prev_ts - ts > same_source_time_sec:
                break
            if abs(prev_lat - lat) <= coord_window_deg and abs(prev_lon - lon) <= coord_window_deg:
                is_dup = True
                break
        if not is_dup:
            unique.append(rec)
            indexed.append((ts, lat, lon))
    return unique


def _date_range_utc(records: list[dict[str, Any]]) -> dict[str, str | None]:
    if not records:
        return {"en_eski": None, "en_yeni": None}
    dates = [r["olay_zamani"] for r in records]
    return {"en_eski": min(dates), "en_yeni": max(dates)}


def deduplicate_records_with_stats(
    records: list[dict[str, Any]],
    *,
    time_window_sec: float = DEFAULT_DEDUP_TIME_SEC,
    historical_time_window_sec: float = HISTORICAL_DEDUP_TIME_SEC,
    historical_cutoff_year: int = HISTORICAL_DEDUP_CUTOFF_YEAR,
    coord_window_deg: float = DEFAULT_DEDUP_COORD_DEG,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """
    1. Her kaynak içinde aynı kayit_id ve <=2 sn / <=coord_window_deg tekrarlarını eler.
    2. Farklı kaynaklar (Kandilli + AFAD) aynı fiziksel depremi bildirdiyse
       ±time_window_sec (historical_cutoff_year öncesi ±historical_time_window_sec)
       ve ±coord_window_deg eşiğinde 1-1 eşleme ile tek sayar.
    Dönüş: (tekil_kayitlar, kaynak_ozeti)
    """
    by_src: dict[str, list[dict[str, Any]]] = {}
    for rec in records:
        src = str(rec.get("kaynak") or "").strip().lower()
        by_src.setdefault(src, []).append(rec)

    k_unique = _dedup_single_source(by_src.get("kandilli", []), coord_window_deg=coord_window_deg)
    a_unique = _dedup_single_source(by_src.get("afad", []), coord_window_deg=coord_window_deg)
    other_unique: list[dict[str, Any]] = []
    for src, recs in sorted(by_src.items()):
        if src not in ("kandilli", "afad"):
            other_unique.extend(_dedup_single_source(recs, coord_window_deg=coord_window_deg))

    # Kandilli olaylarını artan zamana göre indeksleyip AFAD olaylarını ikili aramayla 1-1 eşle
    k_sorted = sorted(k_unique, key=lambda r: (_event_ts(r), r["kayit_id"]))
    k_times = [_event_ts(r) for r in k_sorted]
    k_coords = [(float(r["enlem"]), float(r["boylam"])) for r in k_sorted]
    matched_k_indices: set[int] = set()

    a_only: list[dict[str, Any]] = []
    iki_kaynakta_ortak = 0

    for a_rec in sorted(a_unique, key=lambda r: (_event_ts(r), r["kayit_id"])):
        a_ts = _event_ts(a_rec)
        a_lat = float(a_rec["enlem"])
        a_lon = float(a_rec["boylam"])
        try:
            a_year = int(str(a_rec.get("olay_zamani") or "")[:4])
        except ValueError:
            a_year = historical_cutoff_year
        eff_time_win = historical_time_window_sec if a_year < historical_cutoff_year else time_window_sec
        lo = bisect.bisect_left(k_times, a_ts - eff_time_win)
        hi = bisect.bisect_right(k_times, a_ts + eff_time_win)

        best_idx: int | None = None
        best_score: tuple[float, float] | None = None
        for idx in range(lo, hi):
            if idx in matched_k_indices:
                continue
            k_lat, k_lon = k_coords[idx]
            d_lat = abs(k_lat - a_lat)
            d_lon = abs(k_lon - a_lon)
            if d_lat <= coord_window_deg and d_lon <= coord_window_deg:
                score = (abs(k_times[idx] - a_ts), d_lat + d_lon)
                if best_score is None or score < best_score:
                    best_score = score
                    best_idx = idx
        if best_idx is not None:
            matched_k_indices.add(best_idx)
            iki_kaynakta_ortak += 1
        else:
            a_only.append(a_rec)

    merged = list(k_unique) + a_only
    # Nadiren başka kaynak varsa aynı eşikle birleştir
    if other_unique:
        m_sorted = sorted(merged, key=lambda r: _event_ts(r))
        m_times = [_event_ts(r) for r in m_sorted]
        m_coords = [(float(r["enlem"]), float(r["boylam"])) for r in m_sorted]
        for o_rec in other_unique:
            o_ts = _event_ts(o_rec)
            o_lat, o_lon = float(o_rec["enlem"]), float(o_rec["boylam"])
            lo = bisect.bisect_left(m_times, o_ts - time_window_sec)
            hi = bisect.bisect_right(m_times, o_ts + time_window_sec)
            dup = any(
                abs(m_coords[idx][0] - o_lat) <= coord_window_deg
                and abs(m_coords[idx][1] - o_lon) <= coord_window_deg
                for idx in range(lo, hi)
            )
            if not dup:
                merged.append(o_rec)

    unique = sorted(merged, key=lambda r: (r["olay_zamani"], r["kayit_id"]), reverse=True)
    rule_text = (
        f"±{time_window_sec:g} sn ({historical_cutoff_year} öncesi ±{historical_time_window_sec:g} sn) "
        f"ve ±{coord_window_deg:g}°"
    )
    stats = {
        "kandilli": {
            "ham_tekil_kayit": len(k_unique),
            "arsivdeki_kayit": len(k_unique),
            "yalniz_bu_kaynakta": len(k_unique) - iki_kaynakta_ortak,
            "tarih_araligi_utc": _date_range_utc(k_unique),
        },
        "afad": {
            "ham_tekil_kayit": len(a_unique),
            "arsivdeki_kayit": len(a_only),
            "yalniz_bu_kaynakta": len(a_only),
            "tarih_araligi_utc": _date_range_utc(a_unique),
            "deniz_elendi": 0,
            "katalog_durumu": "not_requested",
            "katalog_hata": "",
        },
        "iki_kaynakta_ortak": iki_kaynakta_ortak,
        "toplam_tekil_kayit": len(unique),
        "eslestirme_kurali": rule_text,
    }
    return unique, stats


def _parse_iso_utc_ts(iso_str: str | None) -> float | None:
    if not iso_str or not isinstance(iso_str, str):
        return None
    try:
        s = iso_str.strip()
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        return datetime.fromisoformat(s).timestamp()
    except ValueError:
        return None


def _matches_any_event(
    rec: dict[str, Any],
    indexed_times: list[float],
    indexed_coords: list[tuple[float, float]],
    *,
    time_window_sec: float,
    historical_time_window_sec: float,
    historical_cutoff_year: int,
    coord_window_deg: float,
    excluded_indices: set[int] | None = None,
) -> int | None:
    """`rec` ile eşleşen en yakın indeksli kaydı (isteğe bağlı 1-1 eşleme ile) döndürür."""
    ts = _event_ts(rec)
    lat = float(rec["enlem"])
    lon = float(rec["boylam"])
    try:
        yr = int(str(rec.get("olay_zamani") or "")[:4])
    except ValueError:
        yr = historical_cutoff_year
    eff_win = historical_time_window_sec if yr < historical_cutoff_year else time_window_sec
    lo = bisect.bisect_left(indexed_times, ts - eff_win)
    hi = bisect.bisect_right(indexed_times, ts + eff_win)

    best_idx: int | None = None
    best_score: tuple[float, float] | None = None
    for idx in range(lo, hi):
        if excluded_indices is not None and idx in excluded_indices:
            continue
        k_lat, k_lon = indexed_coords[idx]
        d_lat = abs(k_lat - lat)
        d_lon = abs(k_lon - lon)
        if d_lat <= coord_window_deg and d_lon <= coord_window_deg:
            score = (abs(indexed_times[idx] - ts), d_lat + d_lon)
            if best_score is None or score < best_score:
                best_score = score
                best_idx = idx
    return best_idx


def _merge_date_ranges(*ranges: dict[str, str | None] | None) -> dict[str, str | None]:
    lo_vals: list[str] = []
    hi_vals: list[str] = []
    for rng in ranges:
        if not isinstance(rng, dict):
            continue
        if rng.get("en_eski"):
            lo_vals.append(str(rng["en_eski"]))
        if rng.get("en_yeni"):
            hi_vals.append(str(rng["en_yeni"]))
    return {
        "en_eski": min(lo_vals) if lo_vals else None,
        "en_yeni": max(hi_vals) if hi_vals else None,
    }


def merge_live_into_baseline(
    base_recs: list[dict[str, Any]],
    baseline_kaynak_ozeti: dict[str, Any],
    live_records: list[dict[str, Any]],
    *,
    time_window_sec: float = DEFAULT_DEDUP_TIME_SEC,
    historical_time_window_sec: float = HISTORICAL_DEDUP_TIME_SEC,
    historical_cutoff_year: int = HISTORICAL_DEDUP_CUTOFF_YEAR,
    coord_window_deg: float = DEFAULT_DEDUP_COORD_DEG,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """
    Artımlı canlı koşuda taban arşivi (`base_recs`) kendi içinde yeniden tekilleştirmeden korur
    ve yalnızca yeni canlı Kandilli/AFAD kayıtlarını tabana ekler (#121).

    - Tabandaki ortak kayıtlar zaten `baseline_kaynak_ozeti["iki_kaynakta_ortak"]` içinde sayıldığı için,
      tabandaki en yeni AFAD tarihinden (`en_yeni`) önce veya eşit zamandaki bir canlı AFAD kaydı
      taban Kandilli kaydıyla eşleşirse `iki_kaynakta_ortak` yeniden artırılmaz.
    - Taban kendi içinde tekrar çapraz eşlenmediği için 1-1 eşlemeden kalan artçı/ikincil AFAD
      kayıtları da yanlışlıkla elenmez.
    """
    base_k = [r for r in base_recs if str(r.get("kaynak") or "").strip().lower() == "kandilli"]
    base_a = [r for r in base_recs if str(r.get("kaynak") or "").strip().lower() == "afad"]
    base_other = [
        r for r in base_recs if str(r.get("kaynak") or "").strip().lower() not in ("kandilli", "afad")
    ]

    base_ortak = int(baseline_kaynak_ozeti.get("iki_kaynakta_ortak") or 0)
    base_afad_meta = baseline_kaynak_ozeti.get("afad") or {}
    base_kandilli_meta = baseline_kaynak_ozeti.get("kandilli") or {}
    base_afad_rng = base_afad_meta.get("tarih_araligi_utc") or {}
    base_kandilli_rng = base_kandilli_meta.get("tarih_araligi_utc") or {}
    base_afad_latest_ts = _parse_iso_utc_ts(base_afad_rng.get("en_yeni"))

    live_k = _dedup_single_source(
        [r for r in live_records if str(r.get("kaynak") or "").strip().lower() == "kandilli"],
        coord_window_deg=coord_window_deg,
    )
    live_a = _dedup_single_source(
        [r for r in live_records if str(r.get("kaynak") or "").strip().lower() == "afad"],
        coord_window_deg=coord_window_deg,
    )

    base_k_sorted = sorted(base_k, key=lambda r: (_event_ts(r), r["kayit_id"]))
    base_k_ids = {r["kayit_id"] for r in base_k_sorted}
    base_k_times = [_event_ts(r) for r in base_k_sorted]
    base_k_coords = [(float(r["enlem"]), float(r["boylam"])) for r in base_k_sorted]

    base_a_sorted = sorted(base_a, key=lambda r: (_event_ts(r), r["kayit_id"]))
    base_a_ids = {r["kayit_id"] for r in base_a_sorted}
    base_a_times = [_event_ts(r) for r in base_a_sorted]
    base_a_coords = [(float(r["enlem"]), float(r["boylam"])) for r in base_a_sorted]

    # 1. Yeni canlı Kandilli kayıtlarını tabanla birleştir
    matched_base_a_indices: set[int] = set()
    new_k: list[dict[str, Any]] = []
    extra_ortak = 0

    for k_rec in sorted(live_k, key=lambda r: (_event_ts(r), r["kayit_id"])):
        if k_rec["kayit_id"] in base_k_ids:
            continue
        if (
            _matches_any_event(
                k_rec,
                base_k_times,
                base_k_coords,
                time_window_sec=2.0,
                historical_time_window_sec=2.0,
                historical_cutoff_year=historical_cutoff_year,
                coord_window_deg=coord_window_deg,
            )
            is not None
        ):
            continue
        new_k.append(k_rec)
        # Tabanda yalnız AFAD olarak bulunan bir depreme canlı Kandilli yetiştiyse 1-1 eşle
        a_idx = _matches_any_event(
            k_rec,
            base_a_times,
            base_a_coords,
            time_window_sec=time_window_sec,
            historical_time_window_sec=historical_time_window_sec,
            historical_cutoff_year=historical_cutoff_year,
            coord_window_deg=coord_window_deg,
            excluded_indices=matched_base_a_indices,
        )
        if a_idx is not None:
            matched_base_a_indices.add(a_idx)
            extra_ortak += 1

    merged_k = list(base_k_sorted) + new_k
    remaining_base_a = [r for i, r in enumerate(base_a_sorted) if i not in matched_base_a_indices]

    new_k_sorted = sorted(new_k, key=lambda r: (_event_ts(r), r["kayit_id"]))
    new_k_times = [_event_ts(r) for r in new_k_sorted]
    new_k_coords = [(float(r["enlem"]), float(r["boylam"])) for r in new_k_sorted]

    # 2. Canlı AFAD kayıtlarını taban + yeni canlı Kandilli ile birleştir
    matched_new_k_indices: set[int] = set()
    matched_base_k_indices: set[int] = set()
    new_a_only: list[dict[str, Any]] = []
    live_a_dates: list[str] = []

    for a_rec in sorted(live_a, key=lambda r: (_event_ts(r), r["kayit_id"])):
        if a_rec["kayit_id"] in base_a_ids:
            continue
        if (
            _matches_any_event(
                a_rec,
                base_a_times,
                base_a_coords,
                time_window_sec=2.0,
                historical_time_window_sec=2.0,
                historical_cutoff_year=historical_cutoff_year,
                coord_window_deg=coord_window_deg,
            )
            is not None
        ):
            continue

        a_ts = _event_ts(a_rec)
        is_after_base_afad = base_afad_latest_ts is None or a_ts > base_afad_latest_ts

        # Önce bu koşuda gelen yeni Kandilli olaylarıyla eşle
        nk_idx = _matches_any_event(
            a_rec,
            new_k_times,
            new_k_coords,
            time_window_sec=time_window_sec,
            historical_time_window_sec=historical_time_window_sec,
            historical_cutoff_year=historical_cutoff_year,
            coord_window_deg=coord_window_deg,
            excluded_indices=matched_new_k_indices,
        )
        if nk_idx is not None:
            matched_new_k_indices.add(nk_idx)
            live_a_dates.append(a_rec["olay_zamani"])
            if is_after_base_afad:
                extra_ortak += 1
            continue

        # Taban Kandilli olaylarıyla eşleşiyorsa tekil toplama ekleme;
        # yalnız tabandaki en yeni AFAD tarihinden sonraki yeni ortakları say
        bk_idx = _matches_any_event(
            a_rec,
            base_k_times,
            base_k_coords,
            time_window_sec=time_window_sec,
            historical_time_window_sec=historical_time_window_sec,
            historical_cutoff_year=historical_cutoff_year,
            coord_window_deg=coord_window_deg,
            excluded_indices=matched_base_k_indices,
        )
        if bk_idx is not None:
            matched_base_k_indices.add(bk_idx)
            live_a_dates.append(a_rec["olay_zamani"])
            if is_after_base_afad:
                extra_ortak += 1
            continue

        new_a_only.append(a_rec)
        live_a_dates.append(a_rec["olay_zamani"])

    merged_a = remaining_base_a + new_a_only
    merged = sorted(
        merged_k + merged_a + base_other,
        key=lambda r: (r["olay_zamani"], r["kayit_id"]),
        reverse=True,
    )

    toplam_ortak = base_ortak + extra_ortak
    k_arsiv = len(merged_k)
    a_arsiv = len(merged_a)
    k_ham = max(k_arsiv, int(base_kandilli_meta.get("ham_tekil_kayit") or k_arsiv))
    a_ham = a_arsiv + toplam_ortak

    live_a_rng = (
        {"en_eski": min(live_a_dates), "en_yeni": max(live_a_dates)} if live_a_dates else None
    )
    afad_out: dict[str, Any] = {
        "ham_tekil_kayit": a_ham,
        "arsivdeki_kayit": a_arsiv,
        "yalniz_bu_kaynakta": a_arsiv,
        "tarih_araligi_utc": _merge_date_ranges(base_afad_rng, _date_range_utc(merged_a), live_a_rng),
        "deniz_elendi": int(base_afad_meta.get("deniz_elendi") or 0),
        "katalog_durumu": str(base_afad_meta.get("katalog_durumu") or "baseline"),
        "katalog_hata": str(base_afad_meta.get("katalog_hata") or ""),
    }
    if base_afad_meta.get("katalog_yil_araligi"):
        afad_out["katalog_yil_araligi"] = base_afad_meta["katalog_yil_araligi"]
    if base_afad_meta.get("katalog_saat_dilimi"):
        afad_out["katalog_saat_dilimi"] = base_afad_meta["katalog_saat_dilimi"]

    rule_text = str(
        baseline_kaynak_ozeti.get("eslestirme_kurali")
        or f"±{time_window_sec:g} sn ({historical_cutoff_year} öncesi ±{historical_time_window_sec:g} sn) ve ±{coord_window_deg:g}°"
    )
    stats = {
        "kandilli": {
            "ham_tekil_kayit": k_ham,
            "arsivdeki_kayit": k_arsiv,
            "yalniz_bu_kaynakta": max(0, k_ham - toplam_ortak),
            "tarih_araligi_utc": _merge_date_ranges(base_kandilli_rng, _date_range_utc(merged_k)),
        },
        "afad": afad_out,
        "iki_kaynakta_ortak": toplam_ortak,
        "toplam_tekil_kayit": len(merged),
        "eslestirme_kurali": rule_text,
    }
    return merged, stats


def deduplicate_records(
    records: list[dict[str, Any]],
    *,
    time_window_sec: float = DEFAULT_DEDUP_TIME_SEC,
    coord_window_deg: float = DEFAULT_DEDUP_COORD_DEG,
) -> list[dict[str, Any]]:
    """
    1. Aynı kayit_id'leri eler.
    2. Farklı kaynaklar (Kandilli + AFAD) aynı fiziksel depremi bildirdiyse
       ±15 saniye ve ±0.25 derece eşiğinde tekilleştirir.
    Sonucu en yeniden en eskiye sıralı döndürür.
    """
    unique, _ = deduplicate_records_with_stats(
        records,
        time_window_sec=time_window_sec,
        coord_window_deg=coord_window_deg,
    )
    return unique


def summarize_records(
    records: list[dict[str, Any]],
    region_code: str,
    region_name: str,
    provinces: frozenset[str],
) -> dict[str, Any]:
    """Toplanan bölgesel deprem verisi için özet istatistik sözlüğü üretir."""
    by_province = Counter(r["il_anahtari"] for r in records)
    by_source = Counter(r["kaynak"] for r in records)
    by_year = Counter(r["olay_zamani"][:4] for r in records)
    by_mag_band = Counter()
    by_district: dict[str, Counter[str]] = {p: Counter() for p in sorted(provinces)}
    matched_count = 0
    unmatched_count = 0
    if region_code == "TR61":
        for d in TR61_DISTRICT_CATALOG:
            if d["il_anahtari"] in by_district:
                by_district[d["il_anahtari"]][d["ilce"]] = 0

    for r in records:
        il_k = r["il_anahtari"]
        if il_k in by_district:
            by_district[il_k][r["ilce"]] += 1
        if r.get("resmi_ilce_eslesti", True):
            matched_count += 1
        else:
            unmatched_count += 1
        m = float(r["buyukluk"])
        if m < 2.0:
            by_mag_band["<2.0"] += 1
        elif m < 3.0:
            by_mag_band["2.0-2.9"] += 1
        elif m < 4.0:
            by_mag_band["3.0-3.9"] += 1
        elif m < 5.0:
            by_mag_band["4.0-4.9"] += 1
        else:
            by_mag_band[">=5.0"] += 1

    dates = [r["olay_zamani"] for r in records]
    top_events = sorted(records, key=lambda r: (float(r["buyukluk"]), r["olay_zamani"]), reverse=True)[:10]

    return {
        "bolge_kodu": region_code,
        "bolge_adi": region_name,
        "hedef_iller": sorted(provinces),
        "toplam_kayit": len(records),
        "resmi_ilce_eslesen_kayit": matched_count,
        "resmi_ilce_eslesmeyen_kayit": unmatched_count,
        "tarih_araligi_utc": {
            "en_eski": min(dates) if dates else None,
            "en_yeni": max(dates) if dates else None,
        },
        "il_dagilimi": {p: by_province.get(p, 0) for p in sorted(provinces)},
        "ilce_dagilimi": {
            p: dict(sorted(by_district[p].items(), key=lambda kv: (-kv[1], kv[0])))
            for p in sorted(provinces)
        },
        "kaynak_dagilimi": dict(sorted(by_source.items())),
        "buyukluk_dagilimi": {
            k: by_mag_band.get(k, 0) for k in ("<2.0", "2.0-2.9", "3.0-3.9", "4.0-4.9", ">=5.0")
        },
        "yillara_gore_kayit": dict(sorted(by_year.items())),
        "en_buyuk_10_deprem": [
            {
                "kayit_id": e["kayit_id"],
                "olay_zamani": e["olay_zamani"],
                "il_anahtari": e["il_anahtari"],
                "ilce": e["ilce"],
                "ilce_anahtari": e.get("ilce_anahtari", ""),
                "buyukluk": e["buyukluk"],
                "buyukluk_turu": e["buyukluk_turu"],
                "derinlik_km": e["derinlik_km"],
                "konum": e["konum"],
                "kaynak": e["kaynak"],
            }
            for e in top_events
        ],
    }


def write_records_csv(records: list[dict[str, Any]], csv_path: Path) -> None:
    """Kayıtları BOM'suz UTF-8 CSV dosyasına yazar."""
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        for rec in records:
            writer.writerow(rec)


def _load_baseline_payload(
    baseline_path: Path, allowed_provinces: frozenset[str], produced_at: str
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """Yerel tarihsel TR61 arşivinden kayıtları ve varsa önceki `kaynak_ozeti` sözlüğünü yükler."""
    if not baseline_path.exists():
        return [], None
    try:
        raw = json.loads(baseline_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return [], None
    out = ((raw or {}).get("payload") or {}).get("output") or {}
    recs = out.get("kayitlar")
    saved_kaynak_ozeti = out.get("kaynak_ozeti") if isinstance(out.get("kaynak_ozeti"), dict) else None
    if not isinstance(recs, list):
        return [], saved_kaynak_ozeti
    cleaned: list[dict[str, Any]] = []
    for item in recs:
        if not isinstance(item, dict):
            continue
        il_k = normalize_il_anahtari(str(item.get("il_anahtari") or item.get("il") or ""))
        if il_k not in allowed_provinces:
            continue
        row = enrich_district_fields(item)
        row["uretim_zamani"] = produced_at
        row.setdefault("eksik_alanlar", [])
        cleaned.append(row)
    return cleaned, saved_kaynak_ozeti


def _load_baseline_records(baseline_path: Path, allowed_provinces: frozenset[str], produced_at: str) -> list[dict[str, Any]]:
    """Yerel tarihsel TR61 arşivinden kayıtları yükler, ilçe normalizasyonu ve taze uretim_zamani uygular."""
    recs, _ = _load_baseline_payload(baseline_path, allowed_provinces, produced_at)
    return recs


def _write_hazard_files(
    hazard: dict[str, Any], faults: dict[str, Any], json_path: Path, csv_path: Path, geojson_path: Path
) -> None:
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(hazard, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_hazard_csv(hazard["ilceler"], csv_path)
    geojson_path.parent.mkdir(parents=True, exist_ok=True)
    geojson_path.write_text(json.dumps(faults, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def collect_region_archive(
    region_code: str = "TR61",
    data_ref: str = "data/ajan1/tr61/tr61-deprem-arsivi-task-result.json",
    *,
    start_date: date = date(1900, 1, 1),
    end_date: date | None = None,
    include_live: bool = True,
    include_afad_catalog: bool = False,
    afad_catalog_start_year: int = DEFAULT_AFAD_CATALOG_START_YEAR,
    afad_cache_dir: Path | None = None,
    resume_afad_cache: bool = False,
    include_hazard: bool = True,
    refresh_hazard: bool = False,
    full_refresh: bool = True,
    baseline_json_path: Path | None = None,
    hazard_json_path: Path | None = None,
    hazard_csv_path: Path | None = None,
    faults_geojson_path: Path | None = None,
    wait_sec: float = 1.0,
    max_attempts: int = 2,
    backoff_sec: float = 2.0,
    allow_issue57_exceptions: bool = True,
    robots_checker: Callable[[str, str], AccessDecision] = evaluate_robots,
    zeqdb_fetcher: Callable[[date, date, tuple[float, float, float, float], str], tuple[int, str, str]] | None = None,
    kandilli_live_fetcher: Callable[[str], tuple[int, str, str]] = _fetch_kandilli_http,
    afad_apiv2_fetcher: Callable[[int], tuple[int, list[dict[str, Any]], str]] | None = None,
    afad_catalog_fetcher: Callable[..., tuple[list[dict[str, Any]], dict[str, Any], list[dict[str, Any]]]] | None = None,
    gem_fetcher: Callable[[], tuple[int, dict[str, Any] | None, str]] | None = None,
    efehr_fetcher: Callable[[float, float, str], tuple[int, list[dict[str, Any]], str]] | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
    red_zarfi: dict[str, Any] | None = None,
    red_turu: int = 0,
    max_red_tur: int = DEFAULT_MAX_RED_TUR,
    run_id: str | None = None,
    seq: int = 1,
    progress_cb: Callable[[str], None] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """
    Hedef İBBS-2 bölgesi (varsayılan TR61: Antalya, Isparta, Burdur) için
    KOERI zeqdb tarihsel arşivi (veya yerel taban + canlı Kandilli/AFAD artımlı tazeleme)
    ve TR61 ilçe bazlı diri fay + EFEHR ESHM20 PGA/Ss/S1 sismik tehlike özetini toplar.
    Dönüş: (task_result_dict, summary_dict)
    """
    code = region_code.strip().upper()
    if code not in REGION_DEFINITIONS:
        raise ValueError(f"Desteklenmeyen bölge kodu: {region_code!r}. Desteklenenler: {sorted(REGION_DEFINITIONS)}")

    region = REGION_DEFINITIONS[code]
    provinces: frozenset[str] = region["iller"]
    bbox: tuple[float, float, float, float] = region["bbox"]
    resolved_end = end_date or datetime.now(timezone.utc).date()

    # 0. Red zarfı doğrulaması ve geri gönderme üst sınır kontrolü
    retry_traces, retry_meta, early_failure = _evaluate_red_context(
        red_zarfi=red_zarfi,
        red_turu=red_turu,
        max_red_tur=max_red_tur,
        source_url=KOERI_ZEQDB_URL,
        data_ref=data_ref,
        run_id=run_id,
        seq=seq,
    )
    if early_failure is not None:
        return early_failure, summarize_records([], code, region["ad"], provinces)

    _zeqdb_fetch = zeqdb_fetcher or (lambda s, e, b, t: _fetch_zeqdb_http(s, e, b, t))
    _afad_fetch = afad_apiv2_fetcher or (lambda lim: _fetch_afad_apiv2_http(lim))

    traces: list[dict[str, Any]] = list(retry_traces)
    all_records: list[dict[str, Any]] = []

    # 1. KOERI robots.txt kontrolü (fail-closed + Issue #57 404 akademik atıf)
    t_rob0 = utc_now_iso()
    koeri_dec = robots_checker(KOERI_ZEQDB_URL, USER_AGENT)
    t_rob1 = utc_now_iso()
    koeri_404_ok = allow_issue57_exceptions and _is_kandilli_issue57_404(koeri_dec)
    koeri_allowed = koeri_dec.status is AccessStatus.ALLOWED or koeri_404_ok
    traces.append({
        "tool": "robots-check",
        "command": (
            f"evaluate_robots('{KOERI_ZEQDB_URL}') -> {koeri_dec.status.value}: {koeri_dec.reason}"
            + (" [Issue #57 @eofdred onayı: 404 + B.Ü. KRDAE-BDTİM akademik atıf]" if koeri_404_ok else "")
        ),
        "started_at": t_rob0,
        "finished_at": t_rob1,
        "exit_code": 0 if koeri_allowed else 1,
    })

    if not koeri_allowed:
        summary_stats = summarize_records([], code, region["ad"], provinces)
        res = build_task_result(
            records=[],
            source_url=KOERI_ZEQDB_URL,
            fetched_at=t_rob1,
            data_ref=data_ref,
            status="failed",
            summary=f"KOERI zeqdb arşivi açılmadı; robots.txt kararı '{koeri_dec.status.value}' ({koeri_dec.reason}).",
            tool_trace=traces,
            run_id=run_id,
            seq=seq,
            retry_metadata=retry_meta,
        )
        return res, summary_stats

    # 2. Tarihsel taban: artımlı modda yerel arşivden yükle, aksi hâlde KOERI zeqdb'den tüm pencereleri çek
    used_baseline = False
    base_recs: list[dict[str, Any]] = []
    baseline_kaynak_ozeti: dict[str, Any] | None = None
    if not full_refresh and baseline_json_path is not None and baseline_json_path.exists():
        t_base0 = utc_now_iso()
        base_recs, baseline_kaynak_ozeti = _load_baseline_payload(baseline_json_path, provinces, t_base0)
        t_base1 = utc_now_iso()
        if base_recs:
            used_baseline = True
            all_records.extend(base_recs)
            traces.append({
                "tool": "tr61-archive-baseline",
                "command": (
                    f"load_baseline('{relative_data_ref(baseline_json_path)}') "
                    f"[KOERI zeqdb + AFAD tarihsel tabanı={len(base_recs)} kayıt, canlı tamamlayıcıyla birleştirilecek]"
                ),
                "started_at": t_base0,
                "finished_at": t_base1,
                "exit_code": 0,
            })
            if progress_cb:
                progress_cb(f"[TR61-TABAN] Yerel tarihsel arşiv yüklendi: {len(base_recs)} kayıt")

    if not used_baseline:
        pending_windows = build_date_windows(start_date, resolved_end)
        queue: list[tuple[date, date]] = list(pending_windows)
        first_req = True

        while queue:
            w_start, w_end = queue.pop(0)
            if not first_req and wait_sec > 0:
                sleep_fn(wait_sec)
            first_req = False

            if progress_cb:
                progress_cb(f"[KOERI-ZEQDB] {code} sorgulanıyor: {w_start.isoformat()} .. {w_end.isoformat()}")

            attempts = max(1, max_attempts)
            exit_code = 1
            html_body = ""
            error_note = ""
            t0 = utc_now_iso()
            t1 = t0

            for attempt in range(1, attempts + 1):
                t0 = utc_now_iso()
                try:
                    exit_code, html_body, error_note = _zeqdb_fetch(w_start, w_end, bbox, "Deprem")
                except Exception as exc:
                    exit_code = 1
                    html_body = ""
                    error_note = f"{type(exc).__name__}: {exc}"
                t1 = utc_now_iso()
                if exit_code == 0:
                    break
                if attempt < attempts and backoff_sec > 0:
                    sleep_fn(backoff_sec * attempt)

            if exit_code != 0:
                traces.append({
                    "tool": "python-requests",
                    "command": (
                        f"KOERI zeqdb {w_start.isoformat()}..{w_end.isoformat()} "
                        f"bbox={bbox} [hata: {error_note}]"
                    ),
                    "started_at": t0,
                    "finished_at": t1,
                    "exit_code": exit_code,
                })
                continue

            parsed_chunk, raw_count = parse_zeqdb_html(
                html_body,
                t1,
                allowed_provinces=provinces,
                earthquake_only=True,
            )

            # 50.000 satır tavanına yaklaşıldıysa pencereyi ikiye böl ve tekrar kuyruğa ekle
            if raw_count >= ZEQDB_SPLIT_THRESHOLD and (w_end - w_start).days >= 2:
                mid = w_start + timedelta(days=(w_end - w_start).days // 2)
                traces.append({
                    "tool": "python-requests",
                    "command": (
                        f"KOERI zeqdb {w_start.isoformat()}..{w_end.isoformat()} "
                        f"ham_satir={raw_count} >= {ZEQDB_SPLIT_THRESHOLD} -> pencere ikiye bölündü"
                    ),
                    "started_at": t0,
                    "finished_at": t1,
                    "exit_code": 0,
                })
                queue.insert(0, (mid + timedelta(days=1), w_end))
                queue.insert(0, (w_start, mid))
                continue

            all_records.extend(parsed_chunk)
            traces.append({
                "tool": "python-requests",
                "command": (
                    f"KOERI zeqdb {w_start.isoformat()}..{w_end.isoformat()} "
                    f"[Kaynak: B.Ü. KRDAE-BDTİM, ham={raw_count}, {code}={len(parsed_chunk)}]"
                ),
                "started_at": t0,
                "finished_at": t1,
                "exit_code": 0,
            })
            if progress_cb:
                progress_cb(
                    f"  -> {w_start.isoformat()}..{w_end.isoformat()}: ham={raw_count}, {code}={len(parsed_chunk)}"
                )

    # 2b. AFAD Deprem Kataloğu tarihsel kayıtları (#121, Playwright, UTC, yıl yıl)
    # Katalog erişilemezse program durmaz; Kandilli ile devam eder ve raporda bildirir.
    afad_katalog_meta: dict[str, Any] | None = None
    if include_afad_catalog:
        cat_start = max(afad_catalog_start_year, start_date.year)
        cat_end = resolved_end.year
        try:
            if afad_catalog_fetcher is not None:
                cat_recs, afad_katalog_meta, cat_traces = afad_catalog_fetcher(
                    provinces,
                    start_year=cat_start,
                    end_year=cat_end,
                    end_date=resolved_end,
                )
            else:
                cat_recs, afad_katalog_meta, cat_traces = collect_afad_catalog_historical(
                    provinces,
                    start_year=cat_start,
                    end_year=cat_end,
                    end_date=resolved_end,
                    wait_sec=max(wait_sec, 1.0),
                    max_attempts=max(max_attempts, 3),
                    allow_issue57_exceptions=allow_issue57_exceptions,
                    robots_checker=robots_checker,
                    raw_cache_dir=afad_cache_dir,
                    resume_from_cache=resume_afad_cache,
                    sleep_fn=sleep_fn,
                    progress_cb=progress_cb,
                )
            traces.extend(cat_traces)
            all_records.extend(cat_recs)
        except Exception as exc:
            t_cat_err = utc_now_iso()
            err_msg = f"{type(exc).__name__}: {exc}"
            afad_katalog_meta = {
                "durum": "failed",
                "hata": err_msg,
                "saat_dilimi": "UTC",
                "yil_araligi": [cat_start, cat_end],
                "istatistik": {"toplam_satir": 0, "deniz_elendi": 0, "bolge_disi_elendi": 0, "gecersiz_elendi": 0, "kabul_edilen": 0},
            }
            traces.append({
                "tool": "playwright",
                "command": f"AFAD Deprem Kataloğu hata verdi (Kandilli ile devam): {err_msg}",
                "started_at": t_cat_err,
                "finished_at": t_cat_err,
                "exit_code": 1,
            })
            if progress_cb:
                progress_cb(f"[AFAD-KATALOG] Alınamadı, Kandilli ile devam ediliyor: {err_msg}")

    # 3. Güncel canlı tamamlayıcılar (zeqdb revizyon gecikmesini kapatmak için)
    live_records: list[dict[str, Any]] = []
    if include_live:
        # 3a. Kandilli canlı bülten (lst0.asp)
        if wait_sec > 0 and not used_baseline:
            sleep_fn(wait_sec)
        t0 = utc_now_iso()
        try:
            k_code, k_text, k_err = kandilli_live_fetcher(KANDILLI_URL)
        except Exception as exc:
            k_code, k_text, k_err = 1, "", f"{type(exc).__name__}: {exc}"
        t1 = utc_now_iso()
        k_recs = (
            [
                enrich_district_fields(r)
                for r in parse_kandilli_text(
                    k_text,
                    t1,
                    max_records=0,
                    allowed_provinces=provinces,
                    max_age_days=None,
                )
            ]
            if k_code == 0
            else []
        )
        live_records.extend(k_recs)
        all_records.extend(k_recs)
        traces.append({
            "tool": "python-requests",
            "command": (
                f"requests.get('{KANDILLI_URL}') [Kaynak: B.Ü. KRDAE-BDTİM canlı, {code}={len(k_recs)}]"
                + (f" [hata: {k_err}]" if k_code != 0 else "")
            ),
            "started_at": t0,
            "finished_at": t1,
            "exit_code": k_code,
        })
        if progress_cb:
            progress_cb(f"[KOERI-CANLI] {code}={len(k_recs)}")

        # 3b. AFAD APIv2 son 1000 kayıt havuzu
        t_ar0 = utc_now_iso()
        afad_dec = robots_checker(AFAD_URL, USER_AGENT)
        t_ar1 = utc_now_iso()
        afad_html_ok = allow_issue57_exceptions and _is_afad_issue57_html_fallback(afad_dec)
        afad_allowed = afad_dec.status is AccessStatus.ALLOWED or afad_html_ok
        traces.append({
            "tool": "robots-check",
            "command": (
                f"evaluate_robots('{AFAD_URL}') -> {afad_dec.status.value}: {afad_dec.reason}"
                + (" [Issue #57 @eofdred onayı: SPA HTML fallback]" if afad_html_ok else "")
            ),
            "started_at": t_ar0,
            "finished_at": t_ar1,
            "exit_code": 0 if afad_allowed else 1,
        })
        if afad_allowed:
            if wait_sec > 0:
                sleep_fn(wait_sec)
            t0 = utc_now_iso()
            try:
                a_code, a_items, a_err = _afad_fetch(1000)
            except Exception as exc:
                a_code, a_items, a_err = 1, [], f"{type(exc).__name__}: {exc}"
            t1 = utc_now_iso()
            a_recs = parse_afad_apiv2_items(a_items, t1, allowed_provinces=provinces) if a_code == 0 else []
            live_records.extend(a_recs)
            all_records.extend(a_recs)
            traces.append({
                "tool": "python-requests",
                "command": (
                    f"requests.get('{AFAD_APIV2_URL}?limit=1000&format=json') "
                    f"[AFAD canlı havuz, {code}={len(a_recs)}]"
                    + (f" [hata: {a_err}]" if a_code != 0 else "")
                ),
                "started_at": t0,
                "finished_at": t1,
                "exit_code": a_code,
            })
            if progress_cb:
                progress_cb(f"[AFAD-APIV2] {code}={len(a_recs)}")

    # Artımlı taban modunda (katalog yeniden çekilmediyse) tabanı bozmadan yalnız yeni canlı olayları ekle
    if used_baseline and not include_afad_catalog and isinstance(baseline_kaynak_ozeti, dict):
        deduped_raw, kaynak_ozeti = merge_live_into_baseline(
            base_recs,
            baseline_kaynak_ozeti,
            live_records,
        )
    else:
        deduped_raw, kaynak_ozeti = deduplicate_records_with_stats(all_records)
        if afad_katalog_meta is not None:
            ist = afad_katalog_meta.get("istatistik") or {}
            kaynak_ozeti["afad"]["deniz_elendi"] = int(ist.get("deniz_elendi") or 0)
            kaynak_ozeti["afad"]["katalog_durumu"] = str(afad_katalog_meta.get("durum") or "unknown")
            kaynak_ozeti["afad"]["katalog_hata"] = str(afad_katalog_meta.get("hata") or "")
            if afad_katalog_meta.get("yil_araligi"):
                kaynak_ozeti["afad"]["katalog_yil_araligi"] = afad_katalog_meta["yil_araligi"]
            if afad_katalog_meta.get("saat_dilimi"):
                kaynak_ozeti["afad"]["katalog_saat_dilimi"] = afad_katalog_meta["saat_dilimi"]
    deduped = [enrich_district_fields(r) for r in deduped_raw]

    fetched_at = utc_now_iso()
    for rec in deduped:
        rec["uretim_zamani"] = fetched_at

    # 4. TR61 ilçe bazlı diri fay + EFEHR ESHM20 PGA/Ss/S1 tehlike özetini ekle
    hazard_paket: dict[str, Any] | None = None
    default_h_json = _REPO_ROOT / "data" / "ajan1" / code.lower() / f"{code.lower()}-ilce-tehlike.json"
    default_h_csv = _REPO_ROOT / "data" / "ajan1" / code.lower() / f"{code.lower()}-ilce-tehlike.csv"
    default_f_geojson = _REPO_ROOT / "data" / "ajan1" / code.lower() / f"{code.lower()}-diri-faylar.geojson"
    resolved_h_json = hazard_json_path or default_h_json
    resolved_h_csv = hazard_csv_path or default_h_csv
    resolved_f_geojson = faults_geojson_path or default_f_geojson

    if include_hazard and code == "TR61":
        cached_hazard = None if refresh_hazard else load_cached_tr61_hazard(resolved_h_json)
        use_cache = cached_hazard is not None and gem_fetcher is None and efehr_fetcher is None
        fresh_faults: dict[str, Any] | None = None
        if use_cache and include_live and hazard_needs_refresh(cached_hazard):
            if progress_cb:
                progress_cb("[TR61-TEHLIKE] Yerel fay/PGA verisi eskimiş, canlı yenileniyor...")
            candidate, candidate_faults = collect_tr61_hazard_and_faults(
                earthquake_records=deduped,
                wait_sec=0,
                max_attempts=1,
                backoff_sec=0,
                allow_404_robots=allow_issue57_exceptions,
                robots_checker=robots_checker,
                efehr_fetcher=bounded_efehr_fetcher(),
                sleep_fn=sleep_fn,
                progress_cb=progress_cb,
            )
            traces.extend(candidate.get("tool_trace") or [])
            # Eksik yenileme sağlam yerel veriyi ezmesin. Eski tarih korunur, son kararı Ajan 3 verir.
            if candidate.get("status") == "success":
                cached_hazard, fresh_faults = candidate, candidate_faults
            elif progress_cb:
                progress_cb("[TR61-TEHLIKE] Yenileme tamamlanamadı, yerel veri eski tarihiyle kullanılıyor.")
        if use_cache:
            t_hz0 = utc_now_iso()
            hazard_paket = merge_earthquake_stats_into_hazard(cached_hazard, deduped, produced_at=fetched_at)
            t_hz1 = utc_now_iso()
            traces.append({
                "tool": "tr61-hazard-merge",
                "command": (
                    f"merge_earthquake_stats_into_hazard('{relative_data_ref(resolved_h_json)}') "
                    f"[43 ilçe fay + ESHM20 PGA/Ss/S1 özeti güncel deprem arşiviyle birleştirildi]"
                ),
                "started_at": t_hz0,
                "finished_at": t_hz1,
                "exit_code": 0,
            })
            if fresh_faults is not None:
                _write_hazard_files(
                    hazard_paket, fresh_faults, resolved_h_json, resolved_h_csv, resolved_f_geojson
                )
        else:
            hazard_paket, faults_fc = collect_tr61_hazard_and_faults(
                earthquake_records=deduped,
                wait_sec=min(wait_sec, 0.25),
                max_attempts=max_attempts,
                backoff_sec=backoff_sec,
                allow_404_robots=allow_issue57_exceptions,
                robots_checker=robots_checker,
                gem_fetcher=gem_fetcher,
                efehr_fetcher=efehr_fetcher,
                sleep_fn=sleep_fn,
                progress_cb=progress_cb,
            )
            traces.extend(hazard_paket.get("tool_trace") or [])
            if hazard_paket.get("status") in ("success", "partial") and (
                hazard_json_path is not None or (gem_fetcher is None and efehr_fetcher is None)
            ):
                _write_hazard_files(
                    hazard_paket, faults_fc, resolved_h_json, resolved_h_csv, resolved_f_geojson
                )

    summary_stats = summarize_records(deduped, code, region["ad"], provinces)
    summary_stats["kaynak_ozeti"] = kaynak_ozeti
    if hazard_paket is not None:
        summary_stats["diri_fay_segment_sayisi"] = hazard_paket.get("diri_fay_segment_sayisi", 0)
        summary_stats["pga_475_ozet_g"] = hazard_paket.get("pga_475_ozet_g", {})
        summary_stats["tehlike_kaynaklari"] = hazard_paket.get("kaynaklar", [])

    il_ozet = ", ".join(f"{k}: {v}" for k, v in summary_stats["il_dagilimi"].items())
    date_rng = summary_stats["tarih_araligi_utc"]
    hazard_note = (
        f" Ayrıca 43 resmi TR61 ilçesi için {hazard_paket.get('diri_fay_segment_sayisi', 0)} diri fay segmenti "
        f"(GEM/EMME-MTA) ve EFEHR ESHM20 PGA/Ss/S1 sismik tehlike metrikleri eklendi."
        if hazard_paket is not None
        else ""
    )
    katalog_durum = str((kaynak_ozeti.get("afad") or {}).get("katalog_durumu") or "")
    if katalog_durum in ("failed", "skipped_robots"):
        afad_source_note = (
            "AFAD Deprem Kataloğundan veri alınamadı; Kandilli verisiyle devam edildi."
        )
    elif katalog_durum == "partial":
        afad_source_note = (
            "AFAD Deprem Kataloğu kısmi alındı; eksik yıllar Kandilli verisiyle sürdürüldü."
        )
    else:
        afad_source_note = (
            f"AFAD Deprem Kataloğu + APIv2 (Kandilli ham tekil: {kaynak_ozeti['kandilli']['ham_tekil_kayit']}, "
            f"AFAD ham tekil: {kaynak_ozeti['afad']['ham_tekil_kayit']}, "
            f"iki kaynakta ortak: {kaynak_ozeti['iki_kaynakta_ortak']})."
        )
    summary_text = (
        f"{region['ad']} için toplam {len(deduped)} tekil deprem kaydı çekildi "
        f"({il_ozet}; resmi ilçe eşleşen: {summary_stats['resmi_ilce_eslesen_kayit']}; "
        f"tarih aralığı UTC: {date_rng['en_eski']} .. {date_rng['en_yeni']}). "
        f"Kaynaklar: B.Ü. KRDAE-BDTİM (Kandilli) arşivi + canlı bülten ve {afad_source_note}{hazard_note}"
        if deduped
        else f"{region['ad']} için kayıt bulunamadı."
    )

    task_result = build_task_result(
        records=deduped,
        source_url=KOERI_ZEQDB_URL,
        fetched_at=fetched_at,
        data_ref=data_ref,
        summary=summary_text,
        tool_trace=traces,
        run_id=run_id,
        seq=seq,
        retry_metadata=retry_meta,
    )
    task_result["payload"]["output"]["bolge"] = {
        "kod": code,
        "ad": region["ad"],
        "iller": sorted(provinces),
        "il_dagilimi": summary_stats["il_dagilimi"],
        "ilce_sayisi": len(TR61_DISTRICT_CATALOG) if code == "TR61" else 0,
        "resmi_ilce_eslesen_kayit": summary_stats["resmi_ilce_eslesen_kayit"],
        "resmi_ilce_eslesmeyen_kayit": summary_stats["resmi_ilce_eslesmeyen_kayit"],
        "tarih_araligi_utc": date_rng,
    }
    task_result["payload"]["output"]["kaynak_ozeti"] = kaynak_ozeti
    if hazard_paket is not None:
        task_result["payload"]["output"]["ilce_tehlike_ozeti"] = hazard_paket.get("ilceler", [])
        task_result["payload"]["output"]["ilce_tehlike_birimleri"] = (
            hazard_paket.get("birimler") or dict(HAZARD_FIELD_UNITS)
        )
        task_result["payload"]["output"]["tehlike_kaynaklari"] = hazard_paket.get("kaynaklar", [])
        task_result["payload"]["output"]["ilce_tehlike_data_ref"] = relative_data_ref(resolved_h_json)
        task_result["payload"]["output"]["diri_fay_geojson_ref"] = relative_data_ref(resolved_f_geojson)

    return task_result, summary_stats


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="EMİN SİGORTA — Ajan 1 Bölgesel Tarihsel Deprem Arşivi + Diri Fay & PGA Toplayıcı (varsayılan: TR61)"
    )
    parser.add_argument(
        "--region",
        default="TR61",
        choices=sorted(REGION_DEFINITIONS.keys()),
        help="İBBS-2 bölge kodu (varsayılan: TR61 — Antalya, Isparta, Burdur)",
    )
    parser.add_argument("--start-year", type=int, default=1900, help="Başlangıç yılı (varsayılan: 1900)")
    parser.add_argument("--end-year", type=int, default=None, help="Bitiş yılı (varsayılan: bugün)")
    parser.add_argument("--no-live", action="store_true", help="Canlı Kandilli/AFAD tamamlayıcılarını atla")
    parser.add_argument("--no-hazard", action="store_true", help="Diri fay / ESHM20 PGA tehlike özetini atla")
    parser.add_argument("--refresh-hazard", action="store_true", help="GEM diri fay ve EFEHR PGA verilerini canlı yeniden çek")
    parser.add_argument(
        "--full-refresh",
        action="store_true",
        help="Yerel tarihsel taban yerine 1900-günümüz KOERI zeqdb + GEM + EFEHR verilerini sıfırdan çeker",
    )
    parser.add_argument(
        "--include-afad-catalog",
        action="store_true",
        help="AFAD Deprem Kataloğu (Playwright, UTC, yıl yıl) tarihsel kayıtlarını da çekip birleştirir (#121)",
    )
    parser.add_argument(
        "--afad-start-year",
        type=int,
        default=DEFAULT_AFAD_CATALOG_START_YEAR,
        help="AFAD Deprem Kataloğu başlangıç yılı (varsayılan: 1990)",
    )
    parser.add_argument("--afad-cache-dir", type=Path, default=None, help="AFAD katalog ham CSV önbellek dizini")
    parser.add_argument("--resume-afad-cache", action="store_true", help="Mevcut AFAD katalog CSV önbelleğinden devam et")
    parser.add_argument("--baseline-json", type=Path, default=None, help="Artımlı modda kullanılacak yerel TR61 arşiv JSON yolu")
    parser.add_argument("--wait-sec", type=float, default=1.0, help="İstekler arası bekleme süresi (sn)")
    parser.add_argument("--max-attempts", type=int, default=2, help="Geçici hatada en fazla deneme sayısı")
    parser.add_argument("--strict-robots", action="store_true", help="Issue #57 istisnalarını devre dışı bırak")
    parser.add_argument("--red-zarfi", type=Path, default=None, help="Ajan 2/3 red zarfı JSON dosya yolu")
    parser.add_argument("--tur", type=int, default=0, help="Mevcut geri gönderme turu (1..max-tur)")
    parser.add_argument("--max-tur", type=int, default=DEFAULT_MAX_RED_TUR, help="Geri gönderme üst sınırı (varsayılan 2)")
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Çıktı task_result JSON yolu (varsayılan: data/ajan1/<bolge>/<bolge>-deprem-arsivi-task-result.json)",
    )
    parser.add_argument(
        "--csv-output",
        type=Path,
        default=None,
        help="Çıktı CSV yolu (varsayılan: data/ajan1/<bolge>/<bolge>-deprem-arsivi.csv)",
    )
    parser.add_argument(
        "--summary-output",
        type=Path,
        default=None,
        help="Çıktı özet JSON yolu (varsayılan: data/ajan1/<bolge>/<bolge>-deprem-ozet.json)",
    )
    parser.add_argument("--run-id", type=str, default=None, help="Çekirdek oturum UUID4 kimliği")
    parser.add_argument("--seq", type=int, default=1, help="Mesaj sıra numarası")
    args = parser.parse_args(argv)

    slug = args.region.lower()
    base_dir = _REPO_ROOT / "data" / "ajan1" / slug
    default_json = base_dir / f"{slug}-deprem-arsivi-task-result.json"
    out_json = args.output or default_json
    out_csv = args.csv_output or (base_dir / f"{slug}-deprem-arsivi.csv")
    out_summary = args.summary_output or (base_dir / f"{slug}-deprem-ozet.json")
    baseline_path = args.baseline_json or default_json

    start_d = date(args.start_year, 1, 1)
    end_d = date(args.end_year, 12, 31) if args.end_year else datetime.now(timezone.utc).date()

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
            source_url=KOERI_ZEQDB_URL,
            data_ref=relative_data_ref(out_json),
            run_id=args.run_id,
            seq=args.seq,
        )
        summary_stats = summarize_records([], args.region, REGION_DEFINITIONS[args.region]["ad"], REGION_DEFINITIONS[args.region]["iller"])
    else:
        result, summary_stats = collect_region_archive(
            region_code=args.region,
            data_ref=relative_data_ref(out_json),
            start_date=start_d,
            end_date=end_d,
            include_live=not args.no_live,
            include_afad_catalog=args.include_afad_catalog,
            afad_catalog_start_year=args.afad_start_year,
            afad_cache_dir=args.afad_cache_dir,
            resume_afad_cache=args.resume_afad_cache,
            include_hazard=not args.no_hazard,
            refresh_hazard=args.refresh_hazard or args.full_refresh,
            full_refresh=args.full_refresh or (not baseline_path.exists()),
            baseline_json_path=baseline_path,
            wait_sec=args.wait_sec,
            max_attempts=args.max_attempts,
            allow_issue57_exceptions=not args.strict_robots,
            red_zarfi=red_envelope,
            red_turu=effective_tur,
            max_red_tur=args.max_tur,
            run_id=args.run_id,
            seq=args.seq,
            progress_cb=lambda msg: print(msg, flush=True),
        )

    records = result["payload"]["output"]["kayitlar"]
    if args.output is None and result["payload"]["status"] == "failed" and not records and out_json.exists():
        print(f"[{args.region}] status=failed records=0 (mevcut taban korunuyor: {out_json})")
        return 1

    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if args.output is None or args.csv_output is not None:
        write_records_csv(records, out_csv)
    if args.output is None or args.summary_output is not None:
        out_summary.parent.mkdir(parents=True, exist_ok=True)
        out_summary.write_text(json.dumps(summary_stats, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(
        f"[{args.region}] status={result['payload']['status']} "
        f"records={len(records)} il_dagilimi={summary_stats['il_dagilimi']}"
    )
    print(f"  JSON : {out_json}")
    if args.output is None or args.csv_output is not None:
        print(f"  CSV  : {out_csv}")
    if args.output is None or args.summary_output is not None:
        print(f"  ÖZET : {out_summary}")
    return 0 if result["payload"]["status"] == "success" else 1


if __name__ == "__main__":
    raise SystemExit(main())
