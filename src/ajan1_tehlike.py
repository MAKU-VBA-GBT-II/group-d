#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Ajan 1 — TR61 (Antalya, Isparta, Burdur) İlçe Bazlı Diri Fay ve Sismik Tehlike Toplayıcısı
Şirket: EMİN SİGORTA (Grup D)
Ders: VBA II / Güncel Bilişim Teknolojileri II (Issue #89)

Açık, oturum/parola/CAPTCHA gerektirmeyen bilimsel kaynaklar:
1. GEM Global Active Faults Database (EMME / MTA Emre vd. diri fay segmentleri):
   https://raw.githubusercontent.com/GEMScienceTools/gem-global-active-faults/master/geojson/gem_active_faults.geojson
2. EFEHR / ETH Zürich — European Seismic Hazard Model 2020 (ESHM20) REST API:
   https://efehr-services.ethz.ch/hazard/api/v1/curves
   (Referans kaya Vs30=800 m/s için PGA, SA[0.20s] ve SA[1.00s] olasılıksal tehlike eğrileri:
    475 yıl / %10 aşılma [DD-2 eşdeğeri], 2475 yıl / %2 aşılma [DD-1 eşdeğeri], 72 yıl / %50 aşılma [DD-3 eşdeğeri])

Çıktılar:
- data/ajan1/tr61/tr61-diri-faylar.geojson   (TR61 + 50 km tampon bölgesindeki diri fay segmentleri)
- data/ajan1/tr61/tr61-ilce-tehlike.json     (43 resmi TR61 ilçesi için fay + PGA/Ss/S1 + tarihsel deprem özeti)
- data/ajan1/tr61/tr61-ilce-tehlike.csv      (Ajan 2, Ajan 3 ve arayüz için 43 satırlık BOM'suz UTF-8 CSV)
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
import threading
import time
from collections import defaultdict
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

import requests

_SRC_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _SRC_DIR.parent
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from ajan1_sources.base import AccessDecision, AccessStatus, evaluate_robots  # noqa: E402
from ajan1_toplayici import USER_AGENT, normalize_il_anahtari, utc_now_iso  # noqa: E402

GEM_ACTIVE_FAULTS_URL = (
    "https://raw.githubusercontent.com/GEMScienceTools/gem-global-active-faults/"
    "master/geojson/gem_active_faults.geojson"
)
EFEHR_CURVES_URL = "https://efehr-services.ethz.ch/hazard/api/v1/curves"
EFEHR_ESHM20_MODEL_ID = 81

# TR61 + ~50 km jeolojik tampon kutusu (min_lat, max_lat, min_lon, max_lon)
TR61_FAULT_BBOX: tuple[float, float, float, float] = (35.30, 39.10, 28.40, 33.40)

# TR61 (Antalya 19, Burdur 11, Isparta 13) — 43 resmi ilçe ve ilçe merkezi WGS84 koordinatları
TR61_DISTRICT_CATALOG: tuple[dict[str, Any], ...] = (
    # Antalya (19 ilçe)
    {"il": "Antalya", "il_anahtari": "ANTALYA", "ilce": "Akseki", "ilce_anahtari": "AKSEKI", "enlem": 37.0494, "boylam": 31.7897},
    {"il": "Antalya", "il_anahtari": "ANTALYA", "ilce": "Aksu", "ilce_anahtari": "AKSU", "enlem": 36.9467, "boylam": 30.8511},
    {"il": "Antalya", "il_anahtari": "ANTALYA", "ilce": "Alanya", "ilce_anahtari": "ALANYA", "enlem": 36.5438, "boylam": 31.9998},
    {"il": "Antalya", "il_anahtari": "ANTALYA", "ilce": "Demre", "ilce_anahtari": "DEMRE", "enlem": 36.2444, "boylam": 29.9850},
    {"il": "Antalya", "il_anahtari": "ANTALYA", "ilce": "Döşemealtı", "ilce_anahtari": "DOSEMEALTI", "enlem": 37.0014, "boylam": 30.6056},
    {"il": "Antalya", "il_anahtari": "ANTALYA", "ilce": "Elmalı", "ilce_anahtari": "ELMALI", "enlem": 36.7358, "boylam": 29.9178},
    {"il": "Antalya", "il_anahtari": "ANTALYA", "ilce": "Finike", "ilce_anahtari": "FINIKE", "enlem": 36.2950, "boylam": 30.1464},
    {"il": "Antalya", "il_anahtari": "ANTALYA", "ilce": "Gazipaşa", "ilce_anahtari": "GAZIPASA", "enlem": 36.2694, "boylam": 32.3178},
    {"il": "Antalya", "il_anahtari": "ANTALYA", "ilce": "Gündoğmuş", "ilce_anahtari": "GUNDOGMUS", "enlem": 36.8114, "boylam": 31.9967},
    {"il": "Antalya", "il_anahtari": "ANTALYA", "ilce": "İbradı", "ilce_anahtari": "IBRADI", "enlem": 37.0972, "boylam": 31.6003},
    {"il": "Antalya", "il_anahtari": "ANTALYA", "ilce": "Kaş", "ilce_anahtari": "KAS", "enlem": 36.2018, "boylam": 29.6377},
    {"il": "Antalya", "il_anahtari": "ANTALYA", "ilce": "Kemer", "ilce_anahtari": "KEMER", "enlem": 36.5978, "boylam": 30.5597},
    {"il": "Antalya", "il_anahtari": "ANTALYA", "ilce": "Kepez", "ilce_anahtari": "KEPEZ", "enlem": 36.9250, "boylam": 30.7133},
    {"il": "Antalya", "il_anahtari": "ANTALYA", "ilce": "Konyaaltı", "ilce_anahtari": "KONYAALTI", "enlem": 36.8686, "boylam": 30.6356},
    {"il": "Antalya", "il_anahtari": "ANTALYA", "ilce": "Korkuteli", "ilce_anahtari": "KORKUTELI", "enlem": 37.0650, "boylam": 30.1958},
    {"il": "Antalya", "il_anahtari": "ANTALYA", "ilce": "Kumluca", "ilce_anahtari": "KUMLUCA", "enlem": 36.3703, "boylam": 30.2869},
    {"il": "Antalya", "il_anahtari": "ANTALYA", "ilce": "Manavgat", "ilce_anahtari": "MANAVGAT", "enlem": 36.7867, "boylam": 31.4431},
    {"il": "Antalya", "il_anahtari": "ANTALYA", "ilce": "Muratpaşa", "ilce_anahtari": "MURATPASA", "enlem": 36.8841, "boylam": 30.7056},
    {"il": "Antalya", "il_anahtari": "ANTALYA", "ilce": "Serik", "ilce_anahtari": "SERIK", "enlem": 36.9167, "boylam": 31.1000},
    # Burdur (11 ilçe)
    {"il": "Burdur", "il_anahtari": "BURDUR", "ilce": "Ağlasun", "ilce_anahtari": "AGLASUN", "enlem": 37.6494, "boylam": 30.5336},
    {"il": "Burdur", "il_anahtari": "BURDUR", "ilce": "Altınyayla", "ilce_anahtari": "ALTINYAYLA", "enlem": 36.9964, "boylam": 29.5436},
    {"il": "Burdur", "il_anahtari": "BURDUR", "ilce": "Bucak", "ilce_anahtari": "BUCAK", "enlem": 37.4592, "boylam": 30.5950},
    {"il": "Burdur", "il_anahtari": "BURDUR", "ilce": "Çavdır", "ilce_anahtari": "CAVDIR", "enlem": 37.1578, "boylam": 29.6914},
    {"il": "Burdur", "il_anahtari": "BURDUR", "ilce": "Çeltikçi", "ilce_anahtari": "CELTIKCI", "enlem": 37.5356, "boylam": 30.4836},
    {"il": "Burdur", "il_anahtari": "BURDUR", "ilce": "Gölhisar", "ilce_anahtari": "GOLHISAR", "enlem": 37.1456, "boylam": 29.5086},
    {"il": "Burdur", "il_anahtari": "BURDUR", "ilce": "Karamanlı", "ilce_anahtari": "KARAMANLI", "enlem": 37.3728, "boylam": 29.8167},
    {"il": "Burdur", "il_anahtari": "BURDUR", "ilce": "Kemer", "ilce_anahtari": "KEMER", "enlem": 37.3500, "boylam": 30.0625},
    {"il": "Burdur", "il_anahtari": "BURDUR", "ilce": "Merkez", "ilce_anahtari": "MERKEZ", "enlem": 37.7203, "boylam": 30.2908},
    {"il": "Burdur", "il_anahtari": "BURDUR", "ilce": "Tefenni", "ilce_anahtari": "TEFENNI", "enlem": 37.3144, "boylam": 29.7764},
    {"il": "Burdur", "il_anahtari": "BURDUR", "ilce": "Yeşilova", "ilce_anahtari": "YESILOVA", "enlem": 37.5081, "boylam": 29.7547},
    # Isparta (13 ilçe)
    {"il": "Isparta", "il_anahtari": "ISPARTA", "ilce": "Aksu", "ilce_anahtari": "AKSU", "enlem": 37.7983, "boylam": 31.0711},
    {"il": "Isparta", "il_anahtari": "ISPARTA", "ilce": "Atabey", "ilce_anahtari": "ATABEY", "enlem": 37.9511, "boylam": 30.6394},
    {"il": "Isparta", "il_anahtari": "ISPARTA", "ilce": "Eğirdir", "ilce_anahtari": "EGIRDIR", "enlem": 37.8742, "boylam": 30.8492},
    {"il": "Isparta", "il_anahtari": "ISPARTA", "ilce": "Gelendost", "ilce_anahtari": "GELENDOST", "enlem": 38.1211, "boylam": 31.0144},
    {"il": "Isparta", "il_anahtari": "ISPARTA", "ilce": "Gönen", "ilce_anahtari": "GONEN", "enlem": 37.9569, "boylam": 30.5117},
    {"il": "Isparta", "il_anahtari": "ISPARTA", "ilce": "Keçiborlu", "ilce_anahtari": "KECIBORLU", "enlem": 37.9439, "boylam": 30.3017},
    {"il": "Isparta", "il_anahtari": "ISPARTA", "ilce": "Merkez", "ilce_anahtari": "MERKEZ", "enlem": 37.7648, "boylam": 30.5566},
    {"il": "Isparta", "il_anahtari": "ISPARTA", "ilce": "Senirkent", "ilce_anahtari": "SENIRKENT", "enlem": 38.1056, "boylam": 30.5486},
    {"il": "Isparta", "il_anahtari": "ISPARTA", "ilce": "Sütçüler", "ilce_anahtari": "SUTCULER", "enlem": 37.4914, "boylam": 30.9850},
    {"il": "Isparta", "il_anahtari": "ISPARTA", "ilce": "Şarkikaraağaç", "ilce_anahtari": "SARKIKARAAGAC", "enlem": 38.0794, "boylam": 31.3664},
    {"il": "Isparta", "il_anahtari": "ISPARTA", "ilce": "Uluborlu", "ilce_anahtari": "ULUBORLU", "enlem": 38.0778, "boylam": 30.4567},
    {"il": "Isparta", "il_anahtari": "ISPARTA", "ilce": "Yalvaç", "ilce_anahtari": "YALVAC", "enlem": 38.2956, "boylam": 31.1778},
    {"il": "Isparta", "il_anahtari": "ISPARTA", "ilce": "Yenişarbademli", "ilce_anahtari": "YENISARBADEMLI", "enlem": 37.7078, "boylam": 31.3858},
)

TR61_DISTRICTS_BY_KEY: dict[tuple[str, str], dict[str, Any]] = {
    (d["il_anahtari"], d["ilce_anahtari"]): d for d in TR61_DISTRICT_CATALOG
}

# Resmi merkez ilçesi bulunan TR61 illeri (Antalya büyükşehir olduğu için ayrı Merkez ilçesi yoktur)
TR61_MERKEZ_PROVINCES: frozenset[str] = frozenset({"BURDUR", "ISPARTA"})

# Tarihsel/yazım farkı eşanlamları
_DISTRICT_ALIASES: dict[tuple[str, str], str] = {
    ("ANTALYA", "KALE"): "DEMRE",
    ("ANTALYA", "DOSEME_ALTI"): "DOSEMEALTI",
    ("ANTALYA", "KONYA_ALTI"): "KONYAALTI",
    ("ANTALYA", "MURAT_PASA"): "MURATPASA",
    ("ANTALYA", "GAZI_PASA"): "GAZIPASA",
    ("BURDUR", "BURDUR"): "MERKEZ",
    ("BURDUR", "BURDUR_MERKEZ"): "MERKEZ",
    ("BURDUR", "ALTIN_YAYLA"): "ALTINYAYLA",
    ("ISPARTA", "ISPARTA"): "MERKEZ",
    ("ISPARTA", "ISPARTA_MERKEZ"): "MERKEZ",
    ("ISPARTA", "SARKI_KARAAGAC"): "SARKIKARAAGAC",
    ("ISPARTA", "SARKIKARAAGAC"): "SARKIKARAAGAC",
    ("ISPARTA", "YENISAR_BADEMLI"): "YENISARBADEMLI",
}

HAZARD_CSV_COLUMNS: list[str] = [
    "il",
    "il_anahtari",
    "ilce",
    "ilce_anahtari",
    "enlem",
    "boylam",
    "pga_475_g",
    "pga_2475_g",
    "pga_72_g",
    "ss_475_g",
    "s1_475_g",
    "tehlike_sinifi",
    "en_yakin_fay_km",
    "en_yakin_fay_id",
    "en_yakin_fay_turu",
    "en_yakin_fay_kayma_hizi_mm_yil",
    "fay_sayisi_10km",
    "fay_sayisi_25km",
    "fay_sayisi_50km",
    "azami_kayma_hizi_25km_mm_yil",
    "deprem_sayisi",
    "m3_ustu_sayisi",
    "m4_ustu_sayisi",
    "m5_ustu_sayisi",
    "maks_buyukluk",
    "maks_buyukluk_turu",
    "maks_buyukluk_tarihi",
    "ort_buyukluk",
    "ort_derinlik_km",
    "toplam_sismik_enerji_log10",
    "son_10_yil_deprem_sayisi",
    "en_son_deprem_zamani",
    "uretim_zamani",
]

# Issue #111: Ajan 1 -> Ajan 2 ilçe tehlike ve deprem özeti alan birimleri
HAZARD_FIELD_UNITS: dict[str, str] = {
    "enlem": "derece (WGS84)",
    "boylam": "derece (WGS84)",
    "pga_475_g": "g",
    "pga_2475_g": "g",
    "pga_72_g": "g",
    "ss_475_g": "g",
    "s1_475_g": "g",
    "en_yakin_fay_km": "km",
    "en_yakin_fay_kayma_hizi_mm_yil": "mm/yıl",
    "fay_sayisi_10km": "adet",
    "fay_sayisi_25km": "adet",
    "fay_sayisi_50km": "adet",
    "azami_kayma_hizi_25km_mm_yil": "mm/yıl",
    "deprem_sayisi": "adet",
    "m3_ustu_sayisi": "adet",
    "m4_ustu_sayisi": "adet",
    "m5_ustu_sayisi": "adet",
    "maks_buyukluk": "M (ölçek: maks_buyukluk_turu)",
    "ort_buyukluk": "M",
    "ort_derinlik_km": "km",
    "toplam_sismik_enerji_log10": "log10(J)",
    "son_10_yil_deprem_sayisi": "adet",
}

_MAG_SCALE_PRIORITY: dict[str, int] = {
    "Mw": 6,
    "Ms": 5,
    "ML": 4,
    "MD": 3,
    "Mb": 2,
    "xM": 1,
}


def normalize_ilce_anahtari(ilce: str) -> str:
    """Türkçe ilçe adını ASCII büyük harf eşleme anahtarına dönüştürür."""
    return normalize_il_anahtari(ilce)


def resolve_tr61_district(
    il_anahtari: str,
    raw_ilce: str,
    *,
    trailing_hyphen_merkez: bool = False,
) -> tuple[str, str, bool]:
    """
    Ham ilçe metnini TR61 resmi 43-ilçe kataloğuna eşler.

    Dönüş: (ilce_gorunen_ad, ilce_anahtari, resmi_ilce_eslesti)
    - KOERI'de 'KÖY- (BURDUR)' veya 'KÖY-(ISPARTA)' biçimindeki sonda tireli kayıtlar
      resmi Merkez ilçeyi gösterir (`trailing_hyphen_merkez=True`).
    - Koordinattan ilçe uydurmaz; bilinmeyen kayıtlar ham adıyla (`resmi_ilce_eslesti=False`) korunur.
    """
    il_key = normalize_il_anahtari(il_anahtari)
    cleaned = (raw_ilce or "").strip()

    if trailing_hyphen_merkez and il_key in TR61_MERKEZ_PROVINCES:
        d = TR61_DISTRICTS_BY_KEY[(il_key, "MERKEZ")]
        return d["ilce"], d["ilce_anahtari"], True

    if not cleaned:
        if il_key in TR61_MERKEZ_PROVINCES:
            d = TR61_DISTRICTS_BY_KEY[(il_key, "MERKEZ")]
            return d["ilce"], d["ilce_anahtari"], True
        return "Merkez", "MERKEZ", False

    key = normalize_ilce_anahtari(cleaned)
    key = _DISTRICT_ALIASES.get((il_key, key), key)
    if (il_key, key) in TR61_DISTRICTS_BY_KEY:
        d = TR61_DISTRICTS_BY_KEY[(il_key, key)]
        return d["ilce"], d["ilce_anahtari"], True

    # Boşluksuz/tiresiz yazım farklarını kontrol et (ör. "SARKI KARAAGAC" -> "SARKIKARAAGAC")
    compact = key.replace("_", "")
    if (il_key, compact) in TR61_DISTRICTS_BY_KEY:
        d = TR61_DISTRICTS_BY_KEY[(il_key, compact)]
        return d["ilce"], d["ilce_anahtari"], True

    return cleaned, key or "MERKEZ", False


def parse_gem_tuple(value: Any) -> float | None:
    """
    GEM Active Faults dize demetlerini ayrıştırır:
      '(1.5,0.0001,3.0427)' -> 1.5
      '(80.0,70.0,90.0)'    -> 80.0
      '(,0.5,1.5)'          -> 1.0 (orta değer yoksa alt-üst ortalama)
    """
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value) if math.isfinite(float(value)) else None
    text = str(value).strip()
    if not text:
        return None
    if text.startswith("(") and text.endswith(")"):
        parts = [p.strip() for p in text[1:-1].split(",")]
        nums: list[float | None] = []
        for p in parts:
            if not p:
                nums.append(None)
            else:
                try:
                    v = float(p)
                    nums.append(v if math.isfinite(v) else None)
                except ValueError:
                    nums.append(None)
        if nums and nums[0] is not None:
            return nums[0]
        valid = [x for x in nums[1:] if x is not None]
        if valid:
            return sum(valid) / len(valid)
        return None
    try:
        v = float(text)
        return v if math.isfinite(v) else None
    except ValueError:
        return None


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """İki WGS84 koordinatı arasındaki büyük daire mesafesini (km) hesaplar."""
    r_earth = 6371.0088
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlam = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlam / 2.0) ** 2
    return 2.0 * r_earth * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def point_to_segment_distance_km(
    lat: float,
    lon: float,
    lat1: float,
    lon1: float,
    lat2: float,
    lon2: float,
) -> float:
    """Bir noktanın (lat, lon) bir doğru parçasına [(lat1, lon1)-(lat2, lon2)] en kısa mesafesini (km) hesaplar."""
    cos_lat = math.cos(math.radians(lat))
    km_per_deg_lat = 111.1949
    km_per_deg_lon = km_per_deg_lat * cos_lat

    x1 = (lon1 - lon) * km_per_deg_lon
    y1 = (lat1 - lat) * km_per_deg_lat
    x2 = (lon2 - lon) * km_per_deg_lon
    y2 = (lat2 - lat) * km_per_deg_lat

    dx = x2 - x1
    dy = y2 - y1
    seg_len_sq = dx * dx + dy * dy
    if seg_len_sq <= 1e-12:
        return haversine_km(lat, lon, lat1, lon1)

    t = max(0.0, min(1.0, -(x1 * dx + y1 * dy) / seg_len_sq))
    proj_lat = lat1 + t * (lat2 - lat1)
    proj_lon = lon1 + t * (lon2 - lon1)
    return haversine_km(lat, lon, proj_lat, proj_lon)


def _iter_linestrings(geometry: dict[str, Any]) -> list[list[tuple[float, float]]]:
    """GeoJSON LineString / MultiLineString geometrisinden [(lat, lon), ...] çizgileri çıkarır."""
    gtype = geometry.get("type")
    coords = geometry.get("coordinates") or []
    lines: list[list[tuple[float, float]]] = []
    if gtype == "LineString":
        pts = [(float(c[1]), float(c[0])) for c in coords if isinstance(c, (list, tuple)) and len(c) >= 2]
        if pts:
            lines.append(pts)
    elif gtype == "MultiLineString":
        for part in coords:
            pts = [(float(c[1]), float(c[0])) for c in part if isinstance(c, (list, tuple)) and len(c) >= 2]
            if pts:
                lines.append(pts)
    return lines


def extract_tr61_faults(
    geojson_obj: dict[str, Any],
    bbox: tuple[float, float, float, float] = TR61_FAULT_BBOX,
) -> dict[str, Any]:
    """
    GEM Global Active Faults GeoJSON dosyasından TR61 + tampon bölgesindeki diri fay segmentlerini süzüp
    hafif GeoJSON FeatureCollection olarak döndürür.
    """
    min_lat, max_lat, min_lon, max_lon = bbox
    selected: list[dict[str, Any]] = []

    for idx, feat in enumerate(geojson_obj.get("features") or []):
        if not isinstance(feat, dict):
            continue
        geom = feat.get("geometry") or {}
        lines = _iter_linestrings(geom)
        if not lines:
            continue
        in_box = any(
            min_lat <= lat <= max_lat and min_lon <= lon <= max_lon
            for line in lines
            for lat, lon in line
        )
        if not in_box:
            continue

        props = feat.get("properties") or {}
        fault_id = str(props.get("catalog_id") or props.get("name") or f"GEM-TR61-{idx:04d}").strip()
        selected.append({
            "type": "Feature",
            "properties": {
                "fault_id": fault_id,
                "name": props.get("name") or fault_id,
                "catalog_name": props.get("catalog_name") or "GEM-EMME",
                "slip_type": props.get("slip_type") or "Bilinmiyor",
                "net_slip_rate_mm_yr": parse_gem_tuple(props.get("net_slip_rate")),
                "average_dip_deg": parse_gem_tuple(props.get("average_dip")),
                "average_rake_deg": parse_gem_tuple(props.get("average_rake")),
                "upper_seis_depth_km": parse_gem_tuple(props.get("upper_seis_depth")),
                "lower_seis_depth_km": parse_gem_tuple(props.get("lower_seis_depth")),
                "epistemic_quality": props.get("epistemic_quality"),
            },
            "geometry": geom,
        })

    return {
        "type": "FeatureCollection",
        "metadata": {
            "bolge_kodu": "TR61",
            "bbox": list(bbox),
            "segment_sayisi": len(selected),
            "kaynak_url": GEM_ACTIVE_FAULTS_URL,
            "kaynak_aciklama": "GEM Global Active Faults Database (EMME / MTA Emre vd. diri fay segmentleri)",
        },
        "features": selected,
    }


def compute_district_fault_metrics(
    lat: float,
    lon: float,
    fault_fc: dict[str, Any],
) -> dict[str, Any]:
    """Bir ilçe merkezi için en yakın diri fay mesafesi, segment yoğunlukları ve kayma hızlarını hesaplar."""
    nearest_dist: float | None = None
    nearest_props: dict[str, Any] = {}
    count_10 = 0
    count_25 = 0
    count_50 = 0
    max_slip_25: float | None = None

    for feat in fault_fc.get("features") or []:
        lines = _iter_linestrings(feat.get("geometry") or {})
        if not lines:
            continue
        seg_min = float("inf")
        for line in lines:
            if len(line) == 1:
                d = haversine_km(lat, lon, line[0][0], line[0][1])
                seg_min = min(seg_min, d)
            else:
                for i in range(len(line) - 1):
                    d = point_to_segment_distance_km(
                        lat, lon, line[i][0], line[i][1], line[i + 1][0], line[i + 1][1]
                    )
                    if d < seg_min:
                        seg_min = d

        props = feat.get("properties") or {}
        slip_rate = parse_gem_tuple(props.get("net_slip_rate_mm_yr"))
        if slip_rate is None:
            slip_rate = parse_gem_tuple(props.get("net_slip_rate"))

        if seg_min <= 10.0:
            count_10 += 1
        if seg_min <= 25.0:
            count_25 += 1
            if slip_rate is not None:
                max_slip_25 = slip_rate if max_slip_25 is None else max(max_slip_25, slip_rate)
        if seg_min <= 50.0:
            count_50 += 1

        if nearest_dist is None or seg_min < nearest_dist:
            nearest_dist = seg_min
            nearest_props = props

    nearest_slip = parse_gem_tuple(nearest_props.get("net_slip_rate_mm_yr"))
    if nearest_slip is None:
        nearest_slip = parse_gem_tuple(nearest_props.get("net_slip_rate"))

    return {
        "en_yakin_fay_km": round(nearest_dist, 2) if nearest_dist is not None else None,
        "en_yakin_fay_id": nearest_props.get("fault_id") or nearest_props.get("catalog_id"),
        "en_yakin_fay_turu": nearest_props.get("slip_type"),
        "en_yakin_fay_kayma_hizi_mm_yil": round(nearest_slip, 3) if nearest_slip is not None else None,
        "fay_sayisi_10km": count_10,
        "fay_sayisi_25km": count_25,
        "fay_sayisi_50km": count_50,
        "azami_kayma_hizi_25km_mm_yil": round(max_slip_25, 3) if max_slip_25 is not None else None,
    }


def interpolate_hazard_poe(points: list[dict[str, Any]], target_poe: float) -> float | None:
    """
    EFEHR ESHM20 50 yıllık aşılma olasılığı eğrisinden (`iml`, `poe`) hedef olasılık için
    log-log enterpolasyonla yer ivmesini (g) hesaplar.
    """
    if not points or not (0.0 < target_poe < 1.0):
        return None
    cleaned = [
        (float(p["iml"]), float(p["poe"]))
        for p in points
        if isinstance(p, dict)
        and isinstance(p.get("iml"), (int, float))
        and isinstance(p.get("poe"), (int, float))
        and float(p["iml"]) > 0
        and float(p["poe"]) > 0
    ]
    cleaned.sort(key=lambda pair: pair[0])
    for i in range(len(cleaned) - 1):
        x1, p1 = cleaned[i]
        x2, p2 = cleaned[i + 1]
        if p1 >= target_poe >= p2 and p1 > p2:
            lx1, lx2 = math.log(x1), math.log(x2)
            ly1, ly2 = math.log(p1), math.log(p2)
            t = (math.log(target_poe) - ly1) / (ly2 - ly1)
            return round(math.exp(lx1 + t * (lx2 - lx1)), 4)
    return None


def classify_pga_hazard(pga_475_g: float | None) -> str:
    """475 yıllık PGA (g, DD-2 eşdeğeri) değerini standart sismik tehlike sınıfına dönüştürür."""
    if pga_475_g is None or not math.isfinite(pga_475_g):
        return "Bilinmiyor"
    if pga_475_g >= 0.30:
        return "Çok Yüksek"
    if pga_475_g >= 0.20:
        return "Yüksek"
    if pga_475_g >= 0.10:
        return "Orta"
    return "Düşük"


def aggregate_district_earthquakes(
    records: list[dict[str, Any]],
    *,
    reference_now: datetime | None = None,
) -> dict[tuple[str, str], dict[str, Any]]:
    """
    Tarihsel deprem kayıtlarını `(il_anahtari, ilce_anahtari)` bazında toplulaştırır.
    Gutenberg-Richter sismik enerji ilişkisi: log10(E_J) = 1.5 * M + 4.8.
    """
    now_dt = reference_now or datetime.now(timezone.utc)
    cutoff_10y = now_dt - timedelta(days=3652)

    grouped: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for rec in records:
        if not isinstance(rec, dict):
            continue
        il_key = normalize_il_anahtari(str(rec.get("il_anahtari") or rec.get("il") or ""))
        ilce_key = str(rec.get("ilce_anahtari") or "").strip()
        if not ilce_key:
            _, ilce_key, _ = resolve_tr61_district(il_key, str(rec.get("ilce") or ""))
        grouped[(il_key, ilce_key)].append(rec)

    stats: dict[tuple[str, str], dict[str, Any]] = {}
    for key, grp in grouped.items():
        mags = [float(r["buyukluk"]) for r in grp if isinstance(r.get("buyukluk"), (int, float))]
        depths = [float(r["derinlik_km"]) for r in grp if isinstance(r.get("derinlik_km"), (int, float))]
        dates = [str(r["olay_zamani"]) for r in grp if isinstance(r.get("olay_zamani"), str)]

        recent_10y = 0
        for ds in dates:
            try:
                dt = datetime.fromisoformat(ds.replace("Z", "+00:00"))
                if dt >= cutoff_10y:
                    recent_10y += 1
            except ValueError:
                pass

        total_energy_j = sum(10.0 ** (1.5 * m + 4.8) for m in mags) if mags else 0.0
        energy_log10 = round(math.log10(total_energy_j), 3) if total_energy_j > 0 else 0.0

        max_rec: dict[str, Any] | None = None
        max_rank: tuple[float, int, str] | None = None
        for r in grp:
            raw_m = r.get("buyukluk")
            if not isinstance(raw_m, (int, float)) or isinstance(raw_m, bool) or not math.isfinite(float(raw_m)):
                continue
            m_val = float(raw_m)
            m_type = str(r.get("buyukluk_turu") or "").strip()
            m_date = str(r.get("olay_zamani") or "")
            rank = (m_val, _MAG_SCALE_PRIORITY.get(m_type, 0), m_date)
            if max_rank is None or rank > max_rank:
                max_rank = rank
                max_rec = r

        maks_turu = (
            (str(max_rec.get("buyukluk_turu") or "").strip() or "M")
            if max_rec is not None
            else None
        )
        maks_tarihi = (
            (str(max_rec.get("olay_zamani") or "").strip() or None)
            if max_rec is not None
            else None
        )

        stats[key] = {
            "deprem_sayisi": len(grp),
            "m3_ustu_sayisi": sum(1 for m in mags if m >= 3.0),
            "m4_ustu_sayisi": sum(1 for m in mags if m >= 4.0),
            "m5_ustu_sayisi": sum(1 for m in mags if m >= 5.0),
            "maks_buyukluk": round(max(mags), 2) if mags else 0.0,
            "maks_buyukluk_turu": maks_turu,
            "maks_buyukluk_tarihi": maks_tarihi,
            "ort_buyukluk": round(sum(mags) / len(mags), 2) if mags else 0.0,
            "ort_derinlik_km": round(sum(depths) / len(depths), 2) if depths else 0.0,
            "toplam_sismik_enerji_log10": energy_log10,
            "son_10_yil_deprem_sayisi": recent_10y,
            "en_son_deprem_zamani": max(dates) if dates else None,
        }
    return stats


def _empty_eq_stats() -> dict[str, Any]:
    return {
        "deprem_sayisi": 0,
        "m3_ustu_sayisi": 0,
        "m4_ustu_sayisi": 0,
        "m5_ustu_sayisi": 0,
        "maks_buyukluk": 0.0,
        "maks_buyukluk_turu": None,
        "maks_buyukluk_tarihi": None,
        "ort_buyukluk": 0.0,
        "ort_derinlik_km": 0.0,
        "toplam_sismik_enerji_log10": 0.0,
        "son_10_yil_deprem_sayisi": 0,
        "en_son_deprem_zamani": None,
    }


def validate_tr61_district_hazard_completeness(
    ilceler: list[dict[str, Any]],
    birimler: dict[str, str] | None = None,
) -> list[str]:
    """
    Issue #111: Teminat önerisi cümlelerinde kullanılacak ilçe verilerinin
    (fay uzaklığı, deprem sayısı, son 10 yıl deprem sayısı, en büyük deprem + ölçeği,
    PGA ve koordinatlar) 43 TR61 ilçesinin tamamında eksiksiz ve birimiyle bulunduğunu doğrular.
    """
    errors: list[str] = []
    if not isinstance(ilceler, list):
        return ["ilce_tehlike_ozeti liste olmalıdır."]

    expected_keys = set(TR61_DISTRICTS_BY_KEY.keys())
    seen_keys: set[tuple[str, str]] = set()

    for idx, row in enumerate(ilceler):
        if not isinstance(row, dict):
            errors.append(f"ilceler[{idx}] sözlük olmalıdır.")
            continue
        key = (str(row.get("il_anahtari") or ""), str(row.get("ilce_anahtari") or ""))
        if key not in expected_keys:
            errors.append(f"ilceler[{idx}] geçersiz TR61 ilçe anahtarı: {key}")
            continue
        if key in seen_keys:
            errors.append(f"ilceler[{idx}] mükerrer ilçe: {key}")
            continue
        seen_keys.add(key)

        label = f"{key[0]}/{key[1]}"
        for num_field, min_val in (
            ("en_yakin_fay_km", 0.0),
            ("pga_475_g", 0.0001),
            ("enlem", 35.0),
            ("boylam", 28.0),
        ):
            val = row.get(num_field)
            if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(float(val)) or float(val) < min_val:
                errors.append(f"{label}.{num_field} eksik veya geçersiz: {val!r}")

        deprem_sayisi = row.get("deprem_sayisi")
        son_10 = row.get("son_10_yil_deprem_sayisi")
        if isinstance(deprem_sayisi, bool) or not isinstance(deprem_sayisi, int) or deprem_sayisi < 0:
            errors.append(f"{label}.deprem_sayisi negatif olmayan tam sayı olmalı: {deprem_sayisi!r}")
        if isinstance(son_10, bool) or not isinstance(son_10, int) or son_10 < 0:
            errors.append(f"{label}.son_10_yil_deprem_sayisi negatif olmayan tam sayı olmalı: {son_10!r}")
        if (
            isinstance(deprem_sayisi, int)
            and not isinstance(deprem_sayisi, bool)
            and isinstance(son_10, int)
            and not isinstance(son_10, bool)
            and son_10 > deprem_sayisi
        ):
            errors.append(f"{label}.son_10_yil_deprem_sayisi ({son_10}) deprem_sayisi ({deprem_sayisi}) değerinden büyük.")

        maks_m = row.get("maks_buyukluk")
        if isinstance(maks_m, bool) or not isinstance(maks_m, (int, float)) or not math.isfinite(float(maks_m)):
            errors.append(f"{label}.maks_buyukluk eksik veya geçersiz: {maks_m!r}")
        elif isinstance(deprem_sayisi, int) and deprem_sayisi > 0:
            if float(maks_m) <= 0:
                errors.append(f"{label}.maks_buyukluk pozitif olmalı (deprem_sayisi={deprem_sayisi}).")
            m_turu = row.get("maks_buyukluk_turu")
            if not isinstance(m_turu, str) or not m_turu.strip():
                errors.append(f"{label}.maks_buyukluk_turu eksik (deprem ölçeği birimi zorunlu).")

    missing = sorted(expected_keys - seen_keys)
    if missing:
        errors.append(f"Eksik TR61 ilçeleri ({len(missing)}): {missing[:5]}")

    if birimler is not None:
        if not isinstance(birimler, dict):
            errors.append("birimler sözlük olmalıdır.")
        else:
            required_unit_fields = (
                "en_yakin_fay_km",
                "deprem_sayisi",
                "son_10_yil_deprem_sayisi",
                "maks_buyukluk",
                "pga_475_g",
                "ort_derinlik_km",
            )
            for field in required_unit_fields:
                unit_val = birimler.get(field)
                if not isinstance(unit_val, str) or not unit_val.strip():
                    errors.append(f"birimler.{field} eksik veya boş.")

    return errors


def _is_public_404_robots_ok(decision: AccessDecision) -> bool:
    """Açık akademik/GitHub uç noktalarında robots.txt'in 404 dönmesi Disallow değildir."""
    return decision.status is AccessStatus.UNKNOWN and "404" in (decision.reason or "")


def _fetch_gem_geojson_http(timeout: int = 60) -> tuple[int, dict[str, Any] | None, str]:
    resp = requests.get(GEM_ACTIVE_FAULTS_URL, headers={"User-Agent": USER_AGENT}, timeout=timeout)
    if resp.status_code != 200:
        return 1, None, f"HTTP {resp.status_code}"
    data = resp.json()
    if not isinstance(data, dict) or not isinstance(data.get("features"), list):
        return 1, None, "GEM GeoJSON beklenmeyen biçimde döndü."
    return 0, data, ""


def _fetch_efehr_curve_http(
    lat: float,
    lon: float,
    imt: str = "PGA",
    model_id: int = EFEHR_ESHM20_MODEL_ID,
    timeout: int = 25,
) -> tuple[int, list[dict[str, Any]], str]:
    resp = requests.get(
        EFEHR_CURVES_URL,
        params={
            "lat": f"{lat:.4f}",
            "lon": f"{lon:.4f}",
            "modelid": str(model_id),
            "imt": imt,
            "aggregationtype": "arithmetic",
            "aggregationlevel": "0.5",
        },
        headers={"User-Agent": USER_AGENT},
        timeout=timeout,
    )
    if resp.status_code != 200:
        return 1, [], f"HTTP {resp.status_code}"
    payload = resp.json()
    curves = payload.get("curves") if isinstance(payload, dict) else None
    if not isinstance(curves, list) or not curves:
        return 1, [], "EFEHR curves yanıtı boş."
    pts = curves[0].get("points")
    if not isinstance(pts, list):
        return 1, [], "EFEHR points dizisi bulunamadı."
    return 0, pts, ""


def collect_tr61_hazard_and_faults(
    earthquake_records: list[dict[str, Any]] | None = None,
    *,
    wait_sec: float = 0.15,
    max_attempts: int = 2,
    backoff_sec: float = 1.5,
    allow_404_robots: bool = True,
    robots_checker: Callable[[str, str], AccessDecision] = evaluate_robots,
    gem_fetcher: Callable[[], tuple[int, dict[str, Any] | None, str]] | None = None,
    efehr_fetcher: Callable[[float, float, str], tuple[int, list[dict[str, Any]], str]] | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
    progress_cb: Callable[[str], None] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """
    43 resmi TR61 ilçesi için:
    1. GEM Global Active Faults Database (EMME / MTA) diri fay mesafeleri ve kayma hızlarını,
    2. EFEHR / ESHM20 PGA (475y/2475y/72y), SA[0.20s] (Ss) ve SA[1.00s] (S1) tehlike değerlerini,
    3. Verilmişse tarihsel TR61 deprem özetlerini
    tek bir ilçe tehlike paketinde birleştirir.

    Dönüş: (ilce_tehlike_paketi_dict, tr61_diri_faylar_geojson_dict)
    """
    _gem_fetch = gem_fetcher or _fetch_gem_geojson_http
    _efehr_fetch = efehr_fetcher or (lambda la, lo, imt: _fetch_efehr_curve_http(la, lo, imt))

    traces: list[dict[str, Any]] = []
    source_refs: list[dict[str, str]] = []

    # 1. GEM Active Faults robots + çekim
    t0 = utc_now_iso()
    gem_dec = robots_checker(GEM_ACTIVE_FAULTS_URL, USER_AGENT)
    t1 = utc_now_iso()
    gem_404_ok = allow_404_robots and _is_public_404_robots_ok(gem_dec)
    gem_allowed = gem_dec.status is AccessStatus.ALLOWED or gem_404_ok
    traces.append({
        "tool": "robots-check",
        "command": (
            f"evaluate_robots('{GEM_ACTIVE_FAULTS_URL}') -> {gem_dec.status.value}: {gem_dec.reason}"
            + (" [Açık GitHub CC-BY-SA veri deposu, 404 Disallow değil]" if gem_404_ok else "")
        ),
        "started_at": t0,
        "finished_at": t1,
        "exit_code": 0 if gem_allowed else 1,
    })

    tr61_faults_fc: dict[str, Any] = {
        "type": "FeatureCollection",
        "metadata": {
            "bolge_kodu": "TR61",
            "bbox": list(TR61_FAULT_BBOX),
            "segment_sayisi": 0,
            "kaynak_url": GEM_ACTIVE_FAULTS_URL,
            "kaynak_aciklama": "GEM Global Active Faults Database (EMME / MTA Emre vd.)",
        },
        "features": [],
    }
    gem_ok = False
    if gem_allowed:
        if progress_cb:
            progress_cb("[GEM-FAULTS] TR61 diri fay segmentleri indiriliyor...")
        t0 = utc_now_iso()
        g_code, g_raw, g_err = 1, None, ""
        for attempt in range(1, max(1, max_attempts) + 1):
            t0 = utc_now_iso()
            try:
                g_code, g_raw, g_err = _gem_fetch()
            except Exception as exc:
                g_code, g_raw, g_err = 1, None, f"{type(exc).__name__}: {exc}"
            t1 = utc_now_iso()
            if g_code == 0 and g_raw is not None:
                break
            if attempt < max_attempts and backoff_sec > 0:
                sleep_fn(backoff_sec * attempt)
        if g_code == 0 and g_raw is not None:
            tr61_faults_fc = extract_tr61_faults(g_raw, bbox=TR61_FAULT_BBOX)
            gem_ok = True
            source_refs.append({
                "ad": "GEM Global Active Faults Database (EMME / MTA)",
                "url": GEM_ACTIVE_FAULTS_URL,
                "fetched_at": t1,
            })
        traces.append({
            "tool": "python-requests",
            "command": (
                f"requests.get('{GEM_ACTIVE_FAULTS_URL}') "
                f"[TR61 diri fay segmenti={len(tr61_faults_fc['features'])}]"
                + (f" [hata: {g_err}]" if not gem_ok else "")
            ),
            "started_at": t0,
            "finished_at": t1,
            "exit_code": 0 if gem_ok else 1,
        })

    # 2. EFEHR ESHM20 robots + 43 ilçe PGA / SA[0.20s] / SA[1.00s] çekimi
    t0 = utc_now_iso()
    efehr_dec = robots_checker(EFEHR_CURVES_URL, USER_AGENT)
    t1 = utc_now_iso()
    efehr_404_ok = allow_404_robots and _is_public_404_robots_ok(efehr_dec)
    efehr_allowed = efehr_dec.status is AccessStatus.ALLOWED or efehr_404_ok
    traces.append({
        "tool": "robots-check",
        "command": (
            f"evaluate_robots('{EFEHR_CURVES_URL}') -> {efehr_dec.status.value}: {efehr_dec.reason}"
            + (" [Açık ETH Zürich EFEHR ESHM20 bilimsel REST API, 404 Disallow değil]" if efehr_404_ok else "")
        ),
        "started_at": t0,
        "finished_at": t1,
        "exit_code": 0 if efehr_allowed else 1,
    })

    efehr_by_key: dict[tuple[str, str], dict[str, float | None]] = {}
    efehr_success_count = 0
    efehr_t0 = utc_now_iso()
    if efehr_allowed:
        if progress_cb:
            progress_cb(f"[EFEHR-ESHM20] {len(TR61_DISTRICT_CATALOG)} TR61 ilçesi için PGA/Ss/S1 tehlike eğrileri çekiliyor...")
        for idx, dist in enumerate(TR61_DISTRICT_CATALOG):
            key = (dist["il_anahtari"], dist["ilce_anahtari"])
            lat, lon = dist["enlem"], dist["boylam"]
            vals: dict[str, float | None] = {
                "pga_475_g": None,
                "pga_2475_g": None,
                "pga_72_g": None,
                "ss_475_g": None,
                "s1_475_g": None,
            }
            for imt in ("PGA", "SA[0.20s]", "SA[1.00s]"):
                if (idx > 0 or imt != "PGA") and wait_sec > 0:
                    sleep_fn(wait_sec)
                c_code, pts, _ = 1, [], ""
                for attempt in range(1, max(1, max_attempts) + 1):
                    try:
                        c_code, pts, _ = _efehr_fetch(lat, lon, imt)
                    except Exception:
                        c_code, pts = 1, []
                    if c_code == 0 and pts:
                        break
                    if attempt < max_attempts and backoff_sec > 0:
                        sleep_fn(backoff_sec * attempt)
                if c_code == 0 and pts:
                    if imt == "PGA":
                        vals["pga_475_g"] = interpolate_hazard_poe(pts, 0.10)
                        vals["pga_2475_g"] = interpolate_hazard_poe(pts, 0.02)
                        vals["pga_72_g"] = interpolate_hazard_poe(pts, 0.50)
                    elif imt == "SA[0.20s]":
                        vals["ss_475_g"] = interpolate_hazard_poe(pts, 0.10)
                    elif imt == "SA[1.00s]":
                        vals["s1_475_g"] = interpolate_hazard_poe(pts, 0.10)
            if vals["pga_475_g"] is not None:
                efehr_success_count += 1
            efehr_by_key[key] = vals
            if progress_cb and (idx + 1) % 10 == 0:
                progress_cb(f"  -> {idx + 1}/{len(TR61_DISTRICT_CATALOG)} ilçe tamamlandı")
    efehr_t1 = utc_now_iso()
    if efehr_success_count > 0:
        source_refs.append({
            "ad": "EFEHR / ETH Zürich ESHM20 (European Seismic Hazard Model 2020, Vs30=800 m/s)",
            "url": f"{EFEHR_CURVES_URL}?modelid={EFEHR_ESHM20_MODEL_ID}&imt=PGA",
            "fetched_at": efehr_t1,
        })
    traces.append({
        "tool": "python-requests",
        "command": (
            f"requests.get('{EFEHR_CURVES_URL}?modelid={EFEHR_ESHM20_MODEL_ID}&imt=PGA,SA[0.20s],SA[1.00s]') "
            f"[TR61 basarili_ilce={efehr_success_count}/{len(TR61_DISTRICT_CATALOG)}]"
        ),
        "started_at": efehr_t0,
        "finished_at": efehr_t1,
        "exit_code": 0 if efehr_success_count > 0 else 1,
    })

    # 3. Tarihsel deprem istatistikleriyle birleştir
    eq_stats = aggregate_district_earthquakes(earthquake_records or [])
    produced_at = utc_now_iso()

    districts_out: list[dict[str, Any]] = []
    for dist in TR61_DISTRICT_CATALOG:
        key = (dist["il_anahtari"], dist["ilce_anahtari"])
        f_metrics = compute_district_fault_metrics(dist["enlem"], dist["boylam"], tr61_faults_fc)
        e_metrics = efehr_by_key.get(key, {
            "pga_475_g": None,
            "pga_2475_g": None,
            "pga_72_g": None,
            "ss_475_g": None,
            "s1_475_g": None,
        })
        q_metrics = eq_stats.get(key, _empty_eq_stats())

        districts_out.append({
            "il": dist["il"],
            "il_anahtari": dist["il_anahtari"],
            "ilce": dist["ilce"],
            "ilce_anahtari": dist["ilce_anahtari"],
            "enlem": dist["enlem"],
            "boylam": dist["boylam"],
            **e_metrics,
            "tehlike_sinifi": classify_pga_hazard(e_metrics["pga_475_g"]),
            **f_metrics,
            **q_metrics,
            "uretim_zamani": produced_at,
        })

    # Özet istatistikler
    pga_vals = [d["pga_475_g"] for d in districts_out if d["pga_475_g"] is not None]
    # Tam başarı için fay segmentleri ve 43 ilçenin PGA, Ss ve S1 değerlerinin tamamı gerekir.
    hazard_complete = len(efehr_by_key) == len(TR61_DISTRICT_CATALOG) and all(
        value is not None for vals in efehr_by_key.values() for value in vals.values()
    )
    status = "success" if (gem_ok and tr61_faults_fc["features"] and hazard_complete) else (
        "partial" if (gem_ok or efehr_success_count > 0) else "failed"
    )
    paket = {
        "bolge_kodu": "TR61",
        "bolge_adi": "TR61 — Batı Akdeniz (Antalya, Isparta, Burdur)",
        "status": status,
        "uretim_zamani": produced_at,
        "ilce_sayisi": len(districts_out),
        "diri_fay_segment_sayisi": len(tr61_faults_fc["features"]),
        "pga_475_ozet_g": {
            "min": min(pga_vals) if pga_vals else None,
            "maks": max(pga_vals) if pga_vals else None,
            "ort": round(sum(pga_vals) / len(pga_vals), 4) if pga_vals else None,
        },
        "birimler": dict(HAZARD_FIELD_UNITS),
        "kaynaklar": source_refs,
        "tool_trace": traces,
        "ilceler": districts_out,
    }
    return paket, tr61_faults_fc


def merge_earthquake_stats_into_hazard(
    hazard_paket: dict[str, Any],
    earthquake_records: list[dict[str, Any]],
    *,
    produced_at: str | None = None,
) -> dict[str, Any]:
    """Mevcut (önbellekli) fay + PGA ilçe tehlike paketinin deprem istatistiklerini taze kayıtlarla günceller."""
    ts = produced_at or utc_now_iso()
    eq_stats = aggregate_district_earthquakes(earthquake_records)
    updated_ilceler: list[dict[str, Any]] = []
    for row in hazard_paket.get("ilceler") or []:
        item = dict(row)
        key = (str(item.get("il_anahtari", "")), str(item.get("ilce_anahtari", "")))
        item.update(eq_stats.get(key, _empty_eq_stats()))
        item["uretim_zamani"] = ts
        updated_ilceler.append(item)

    merged = dict(hazard_paket)
    merged["uretim_zamani"] = ts
    merged["birimler"] = dict(HAZARD_FIELD_UNITS)
    merged["ilceler"] = updated_ilceler
    return merged


def write_hazard_csv(ilceler: list[dict[str, Any]], csv_path: Path) -> None:
    """43 TR61 ilçesinin fay + PGA + deprem özetini BOM'suz UTF-8 CSV olarak yazar."""
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=HAZARD_CSV_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        for row in ilceler:
            writer.writerow(row)


def load_cached_tr61_hazard(hazard_json_path: Path) -> dict[str, Any] | None:
    """Önceden üretilmiş tr61-ilce-tehlike.json dosyasını okur; yoksa None döner."""
    if not hazard_json_path.exists():
        return None
    try:
        data = json.loads(hazard_json_path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("ilceler"), list) and data["ilceler"]:
            return data
    except (OSError, json.JSONDecodeError):
        return None
    return None


# Ajan 3 tehlike kaynağını 14 gün sonra reddeder. İki günlük pay bırakılarak yenilenir.
HAZARD_REFRESH_AFTER = timedelta(days=12)
# Ajan araçları uzun komutları yaklaşık iki dakikada kesebildiği için yenileme kısa tutulur.
AUTO_REFRESH_BUDGET_SEC = 75.0
AUTO_REFRESH_WORKERS = 4
AUTO_REFRESH_MAX_CONSECUTIVE_FAILURES = 3


def hazard_needs_refresh(hazard_paket: dict[str, Any], now: datetime | None = None) -> bool:
    """Kaynaklardan biri eskiyse, tarihi okunamıyorsa veya gelecekteyse True döner."""
    now = now or datetime.now(timezone.utc)
    sources = hazard_paket.get("kaynaklar")
    if not isinstance(sources, list) or not sources:
        return True
    for source in sources:
        try:
            fetched = datetime.fromisoformat(source["fetched_at"].replace("Z", "+00:00"))
            if not timedelta(0) <= now - fetched < HAZARD_REFRESH_AFTER:
                return True
        except (AttributeError, KeyError, TypeError, ValueError):
            return True
    return False


def bounded_efehr_fetcher(
    fetcher: Callable[[float, float, str], tuple[int, list[dict[str, Any]], str]] | None = None,
    *,
    budget_sec: float = AUTO_REFRESH_BUDGET_SEC,
    clock: Callable[[], float] = time.monotonic,
) -> Callable[[float, float, str], tuple[int, list[dict[str, Any]], str]]:
    """43 ilçenin eğrilerini en fazla dört eşzamanlı istekle çeker.

    İstekler ilk çağrıda, yani robots.txt izninden sonra başlar. Süre dolunca veya
    servis art arda hata verince yeni istek gönderilmez.
    """
    fetch = fetcher or _fetch_efehr_curve_http
    lock = threading.Lock()
    failures = 0
    deadline = 0.0
    futures: dict[tuple[float, float, str], Future] = {}

    def fetch_one(lat: float, lon: float, imt: str) -> tuple[int, list[dict[str, Any]], str]:
        nonlocal failures
        for _ in range(2):  # Geçici tek hata için bir tekrar
            with lock:
                stopped = failures >= AUTO_REFRESH_MAX_CONSECUTIVE_FAILURES
            if stopped or clock() >= deadline:
                return 1, [], "Otomatik yenileme sınırına ulaşıldı"
            try:
                code, points, error = fetch(lat, lon, imt)
            except Exception as exc:
                code, points, error = 1, [], f"{type(exc).__name__}: {exc}"
            ok = code == 0 and bool(points)
            with lock:
                failures = 0 if ok else failures + 1
            if ok:
                break
        return code, points, error

    def bounded(lat: float, lon: float, imt: str) -> tuple[int, list[dict[str, Any]], str]:
        nonlocal deadline
        if not futures:
            deadline = clock() + budget_sec
            pool = ThreadPoolExecutor(max_workers=AUTO_REFRESH_WORKERS)
            for dist in TR61_DISTRICT_CATALOG:
                for name in ("PGA", "SA[0.20s]", "SA[1.00s]"):
                    key = (dist["enlem"], dist["boylam"], name)
                    futures[key] = pool.submit(fetch_one, *key)
            pool.shutdown(wait=False)
        return futures[lat, lon, imt].result()

    return bounded


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="EMİN SİGORTA — Ajan 1 TR61 İlçe Bazlı Diri Fay (GEM/EMME) ve Sismik Tehlike (EFEHR ESHM20) Toplayıcısı"
    )
    parser.add_argument(
        "--earthquakes-json",
        type=Path,
        default=_REPO_ROOT / "data" / "ajan1" / "tr61" / "tr61-deprem-arsivi-task-result.json",
        help="Tarihsel deprem kayıtlarını içeren Ajan 1 task_result JSON yolu (opsiyonel)",
    )
    parser.add_argument(
        "--output-json",
        type=Path,
        default=_REPO_ROOT / "data" / "ajan1" / "tr61" / "tr61-ilce-tehlike.json",
        help="Çıktı ilçe tehlike JSON yolu",
    )
    parser.add_argument(
        "--output-csv",
        type=Path,
        default=_REPO_ROOT / "data" / "ajan1" / "tr61" / "tr61-ilce-tehlike.csv",
        help="Çıktı ilçe tehlike CSV yolu",
    )
    parser.add_argument(
        "--faults-geojson",
        type=Path,
        default=_REPO_ROOT / "data" / "ajan1" / "tr61" / "tr61-diri-faylar.geojson",
        help="Çıktı TR61 diri faylar GeoJSON yolu",
    )
    parser.add_argument("--wait-sec", type=float, default=0.15, help="EFEHR istekleri arası bekleme (sn)")
    parser.add_argument("--strict-robots", action="store_true", help="404 robots.txt istisnasını devre dışı bırak")
    args = parser.parse_args(argv)

    eq_records: list[dict[str, Any]] = []
    if args.earthquakes_json and args.earthquakes_json.exists():
        raw = json.loads(args.earthquakes_json.read_text(encoding="utf-8"))
        eq_records = (((raw or {}).get("payload") or {}).get("output") or {}).get("kayitlar") or []

    paket, faults_fc = collect_tr61_hazard_and_faults(
        earthquake_records=eq_records,
        wait_sec=args.wait_sec,
        allow_404_robots=not args.strict_robots,
        progress_cb=lambda msg: print(msg, flush=True),
    )

    args.output_json.parent.mkdir(parents=True, exist_ok=True)
    args.output_json.write_text(json.dumps(paket, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_hazard_csv(paket["ilceler"], args.output_csv)
    args.faults_geojson.parent.mkdir(parents=True, exist_ok=True)
    args.faults_geojson.write_text(json.dumps(faults_fc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(
        f"[TR61-TEHLIKE] status={paket['status']} ilce={paket['ilce_sayisi']} "
        f"fay_segmenti={paket['diri_fay_segment_sayisi']} pga_475_g={paket['pga_475_ozet_g']}"
    )
    print(f"  JSON    : {args.output_json}")
    print(f"  CSV     : {args.output_csv}")
    print(f"  GEOJSON : {args.faults_geojson}")
    return 0 if paket["status"] in ("success", "partial") else 1


if __name__ == "__main__":
    raise SystemExit(main())
