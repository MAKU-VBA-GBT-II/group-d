#!/usr/bin/env python3
"""
EMİN SİGORTA (Grup D) — TR61 Portföy Kapsamı, Ekran Özeti ve Kurumsal PDF Rapor Üreticisi.

Kurallar (#89, #90, #110, #111, #112, #113):
- Örnek portföy veya yüklenen kullanıcı CSV'sini doğrular ve il/ilçe filtresi uygular,
- Ajan 2 ilçe katsayı/karar/öneri sonuçlarını Ajan 1 `ilce_tehlike_ozeti` katmanıyla birleştirir,
- Yalnızca Ajan 3 `onay` kararlı koşular için antetli, logolu, SVG grafikli ve gömülü SIL OFL
  Türkçe yazı tipli dikey A4 kurumsal PDF üretir (Playwright HTML/CSS),
- Red veya iptal durumlarında nihai PDF üretmez; genel PDF'de poliçe kimlikleri yayımlamaz.
"""

from __future__ import annotations

import asyncio
import base64
import csv
import hashlib
import html
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from matplotlib import rc_context
from matplotlib.figure import Figure
from playwright.sync_api import sync_playwright

try:
    from .ajan2_tr61 import PolicyValidationError, validate_policies
    from .simulasyon import TR61_IL_ILCE_REHBERI, il_anahtari_uret
except ImportError:
    from ajan2_tr61 import PolicyValidationError, validate_policies
    from simulasyon import TR61_IL_ILCE_REHBERI, il_anahtari_uret


REQUIRED_POLICY_COLUMNS = {
    "police_id",
    "il",
    "ilce",
    "il_anahtari",
    "police_turu",
    "bina_yasi",
}

TR61_EXPECTED_KEYS = {
    (il_anahtari_uret(il), il_anahtari_uret(ilce))
    for il, ilceler in TR61_IL_ILCE_REHBERI.items()
    for ilce in ilceler
}

_REPO_ROOT = Path(__file__).resolve().parent.parent
_MARKA_DIR = _REPO_ROOT / "assets" / "marka"
_MARKA_FONTS_DIR = _MARKA_DIR / "fonts"
_LOGO_YATAY_FILE = _MARKA_DIR / "logo-yatay.svg"
_LOGO_ISARET_BEYAZ_FILE = _MARKA_DIR / "logo-isaret-beyaz.svg"

_MARKA_KOYU = "#0E3A53"
_MARKA_ANA = "#0B6699"
_MARKA_VURGU = "#BF4F26"
_MARKA_ANA_ACIK = "#E5F0F6"
_MARKA_VURGU_ACIK = "#FAEBE4"
_GRI_METIN = "#1F2A30"
_GRI_IKINCIL = "#5B6870"
_GRI_ORTA = "#7A878E"
_GRI_CIZGI = "#D5DBDE"
_GRI_ZEMIN = "#F3F5F6"

_MARKA_GRAFIK_PALETI: Dict[str, Any] = {
    "ana": _MARKA_KOYU,
    "vurgu": _MARKA_ANA,
    "alt": _MARKA_ANA,
    "orta": _GRI_ORTA,
    "ust": _MARKA_VURGU,
    "metin": _GRI_METIN,
    "ikincil_metin": _GRI_IKINCIL,
    "izgara": _GRI_CIZGI,
    "yuzey": _GRI_ZEMIN,
    "arka_plan": "#FFFFFF",
    "sinir": _GRI_CIZGI,
    "yazi_tipi": ["Source Sans 3", "Source Sans 3 Semibold", "DejaVu Sans"],
}


def _load_svg_file(path: Path, fallback_title: str = "Emin Sigorta") -> str:
    if path.exists():
        text = path.read_text(encoding="utf-8")
        idx = text.find("<svg")
        if idx != -1:
            return text[idx:]
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" role="img" aria-label="{html.escape(fallback_title)}">'
        '<path fill="#0E3A53" d="M6 6H45L42.6 16H17V27H39.96L37.56 37H17V48H34.92L32.52 58H6Z"/>'
        '<path fill="#BF4F26" d="M47.6 2H58V12H45.2ZM42.56 23H52V33H40.16ZM37.52 44H58V54H35.12Z"/>'
        "</svg>"
    )


def _register_marka_matplotlib_fonts() -> None:
    """`assets/marka/fonts/*.ttf` yazı tiplerini matplotlib font yöneticisine ekler."""
    if not _MARKA_FONTS_DIR.exists():
        return
    try:
        from matplotlib import font_manager

        for font_file in sorted(_MARKA_FONTS_DIR.glob("*.ttf")):
            font_manager.fontManager.addfont(str(font_file))
    except Exception:
        pass


def read_policy_csv_rows(
    csv_path: Optional[Path] = None,
    csv_bytes: Optional[bytes] = None,
) -> Tuple[List[str], List[Dict[str, str]]]:
    """Poliçe CSV içeriğini sıkı başlık ve satır bütünlüğü kontrolüyle okur."""
    if csv_bytes is not None:
        try:
            text = csv_bytes.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise PolicyValidationError("CSV dosyası UTF-8 kodlamalı olmalıdır.") from exc
        stream: Iterable[str] = io.StringIO(text, newline="")
    elif csv_path is not None:
        try:
            text = Path(csv_path).read_text(encoding="utf-8-sig")
        except (OSError, UnicodeDecodeError) as exc:
            raise PolicyValidationError(f"Poliçe CSV okunamadı: {exc}") from exc
        stream = io.StringIO(text, newline="")
    else:
        raise PolicyValidationError("Poliçe CSV kaynağı belirtilmedi.")

    try:
        reader = csv.DictReader(stream, strict=True)
        headers = list(reader.fieldnames or [])
        if not REQUIRED_POLICY_COLUMNS.issubset(headers) or len(set(headers)) != len(headers):
            raise PolicyValidationError("CSV başlıkları eksik veya mükerrer.")
        rows = list(reader)
        if any(None in row or any(v is None for v in row.values()) for row in rows):
            raise PolicyValidationError("CSV satır uzunluğu başlıkla uyuşmuyor.")
    except csv.Error as exc:
        raise PolicyValidationError(f"CSV ayrıştırma hatası: {exc}") from exc

    if not rows:
        raise PolicyValidationError("Poliçe CSV dosyası boş olamaz.")
    return headers, rows


def inspect_policy_catalog(
    csv_path: Optional[Path] = None,
    csv_bytes: Optional[bytes] = None,
    *,
    is_tr61: bool = True,
) -> Dict[str, Any]:
    """CSV satırlarını doğrular ve il/ilçe filtre seçeneklerini döndürür."""
    headers, rows = read_policy_csv_rows(csv_path=csv_path, csv_bytes=csv_bytes)
    if is_tr61:
        groups = validate_policies(rows, TR61_EXPECTED_KEYS, allow_subset=True, require_premium=False)
        district_keys = sorted(groups.keys())
    else:
        district_keys = sorted(
            {(il_anahtari_uret(r.get("il", "")), il_anahtari_uret(r.get("ilce", ""))) for r in rows}
        )

    iller_map: Dict[str, str] = {}
    ilce_options: List[Tuple[str, str, str]] = []
    seen_ilce: set[Tuple[str, str]] = set()
    for row in rows:
        il_key = il_anahtari_uret(row["il"])
        ilce_key = il_anahtari_uret(row["ilce"])
        iller_map.setdefault(il_key, row["il"].strip())
        if (il_key, ilce_key) not in seen_ilce:
            seen_ilce.add((il_key, ilce_key))
            ilce_options.append((il_key, ilce_key, f"{row['il'].strip()} / {row['ilce'].strip()}"))

    ilce_options.sort(key=lambda item: (item[0], item[1]))
    return {
        "headers": headers,
        "rows": rows,
        "policy_count": len(rows),
        "district_keys": district_keys,
        "iller": sorted(iller_map.items(), key=lambda kv: kv[0]),
        "ilceler": ilce_options,
        "is_full_tr61": is_tr61 and len(district_keys) == len(TR61_EXPECTED_KEYS),
    }


def prepare_policy_csv_for_chain(
    repo_root: Path,
    *,
    source: str,
    uploaded_bytes: Optional[bytes] = None,
    selected_il_keys: Optional[Sequence[str]] = None,
    selected_ilce_keys: Optional[Sequence[Tuple[str, str]]] = None,
) -> Dict[str, Any]:
    """
    Ajan 2 ve Ajan 3'e geçirilecek ortak poliçe CSV yolunu ve kapsam bilgisini hazırlar.

    Özel CSV yüklendiğinde veya il/ilçe alt filtresi seçildiğinde filtrelenmiş CSV dosyasını
    `runs/_secili_portfoy/` altına BOM'suz UTF-8 olarak yazar; böylece Ajan 2 ve Ajan 3
    kesinlikle aynı dosyayı işler ve denetler.
    """
    is_tr61 = source == "tr61-arsiv"
    default_csv = repo_root / ("data/policeler-tr61.csv" if is_tr61 else "data/policeler.csv")
    is_custom_csv = uploaded_bytes is not None

    catalog = inspect_policy_catalog(
        csv_path=None if is_custom_csv else default_csv,
        csv_bytes=uploaded_bytes,
        is_tr61=is_tr61,
    )
    headers: List[str] = catalog["headers"]
    rows: List[Dict[str, str]] = catalog["rows"]

    il_filter = {k.strip().upper() for k in (selected_il_keys or []) if str(k).strip()}
    ilce_filter = {(a.strip().upper(), b.strip().upper()) for a, b in (selected_ilce_keys or [])}

    has_filter = bool(il_filter or ilce_filter)
    if has_filter:
        filtered: List[Dict[str, str]] = []
        for row in rows:
            r_il = il_anahtari_uret(row["il"])
            r_ilce = il_anahtari_uret(row["ilce"])
            if il_filter and r_il not in il_filter:
                continue
            if ilce_filter and (r_il, r_ilce) not in ilce_filter:
                continue
            filtered.append(row)
        rows = filtered
        if not rows:
            raise PolicyValidationError("Seçilen il/ilçe filtresiyle eşleşen poliçe bulunamadı.")

    if is_tr61:
        groups = validate_policies(rows, TR61_EXPECTED_KEYS, allow_subset=True, require_premium=False)
        district_keys = sorted(groups.keys())
        allow_subset = len(district_keys) < len(TR61_EXPECTED_KEYS)
        scope_label = (
            f"Tam TR61 ({len(TR61_EXPECTED_KEYS)} ilçe)"
            if not allow_subset
            else f"Seçilen ilçeler ({len(district_keys)} ilçe)"
        )
    else:
        district_keys = sorted(
            {(il_anahtari_uret(r.get("il", "")), il_anahtari_uret(r.get("ilce", ""))) for r in rows}
        )
        allow_subset = has_filter or is_custom_csv
        scope_label = f"Seçilen kapsam ({len(district_keys)} ilçe)" if has_filter else "Genel portföy"

    reference_csv_path: Optional[Path] = None
    if not is_custom_csv and not has_filter:
        target_csv = default_csv
    else:
        buf = io.StringIO(newline="")
        writer = csv.DictWriter(buf, fieldnames=headers, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
        csv_text = buf.getvalue()
        digest = hashlib.sha256(csv_text.encode("utf-8")).hexdigest()[:12]
        out_dir = repo_root / "runs" / "_secili_portfoy"
        out_dir.mkdir(parents=True, exist_ok=True)
        prefix = "kullanici" if is_custom_csv else "filtreli"
        target_csv = out_dir / f"{prefix}_policeler_{digest}.csv"
        target_csv.write_text(csv_text, encoding="utf-8", newline="")
        if is_custom_csv and has_filter and uploaded_bytes is not None:
            raw_text = uploaded_bytes.decode("utf-8-sig")
            ref_digest = hashlib.sha256(raw_text.encode("utf-8")).hexdigest()[:12]
            reference_csv_path = out_dir / f"kullanici_referans_{ref_digest}.csv"
            reference_csv_path.write_text(raw_text, encoding="utf-8", newline="")

    return {
        "csv_path": target_csv,
        "reference_csv_path": reference_csv_path,
        "allow_subset": allow_subset,
        "district_keys": district_keys,
        "policy_count": len(rows),
        "scope_label": scope_label,
        "is_custom_csv": is_custom_csv,
    }


def describe_coefficient(katsayi: float) -> Tuple[str, str]:
    """
    Katsayının 1.00 referansına göre yönünü ve okunabilir açıklamasını döndürür (#112).

    Dönüş: (yon: 'altinda' | 'esit' | 'ustunde', aciklama: str)
    """
    rounded = round(float(katsayi), 2)
    diff_pct = round((float(katsayi) - 1.0) * 100)
    if rounded == 1.0 or diff_pct == 0:
        return "esit", "ortalama düzeyde"
    if rounded > 1.0:
        return "ustunde", f"ortalamanın %{abs(diff_pct)} üstünde"
    return "altinda", f"ortalamanın %{abs(diff_pct)} altında"


def normalize_decision_label(raw: Any) -> str:
    """Teminat karar yönünü ('artır', 'koru', 'azalt' veya '') olarak normalize eder (#110)."""
    text = str(raw or "").strip().lower()
    mapping = {
        "artir": "artır",
        "artır": "artır",
        "artirma": "artır",
        "artırma": "artır",
        "increase": "artır",
        "koru": "koru",
        "koruma": "koru",
        "keep": "koru",
        "maintain": "koru",
        "azalt": "azalt",
        "azaltma": "azalt",
        "decrease": "azalt",
        "reduce": "azalt",
    }
    return mapping.get(text, "")


def _find_latest_step_artifact(record: Dict[str, Any], agent_name: str, repo_root: Path) -> Optional[Path]:
    steps = record.get("steps") or []
    for step in reversed(steps):
        if step.get("agent") == agent_name and step.get("artifact_path"):
            candidate = Path(str(step["artifact_path"]))
            resolved = candidate if candidate.is_absolute() else (repo_root / candidate)
            if resolved.exists():
                return resolved
    fallback_key = f"{agent_name}_artifact_path"
    if record.get(fallback_key):
        candidate = Path(str(record[fallback_key]))
        resolved = candidate if candidate.is_absolute() else (repo_root / candidate)
        if resolved.exists():
            return resolved
    return None


def v2_ozet(row: Dict[str, Any], *, include_branch_recommendations: bool = True) -> Dict[str, Any]:
    """İlçe satırındaki 2025 nüfus ve branş bilgilerini özetler; V2 TL/öneri alanlarını korur."""
    n = row.get("nufus") or {}
    fields: Dict[str, Any] = {
        "2025 nüfusu": n.get("deger", 0),
        "Nüfus katkısı (puan)": round(float(n.get("risk_katkisi", 0.0)), 3),
    }
    branslar = row.get("branslar") or {}
    branch_names = ["DASK", "Konut"]
    if "iş yeri" in branslar or "is_yeri" in branslar:
        branch_names.append("İş Yeri")
    for name in branch_names:
        key_l = name.lower()
        group = branslar.get(key_l) or branslar.get("is_yeri" if name == "İş Yeri" else key_l) or {}
        fields[name + " adet"] = group.get("police_sayisi", 0)
        if "ortalama_mevcut_prim_tl" in group:
            v_cur = group.get("ortalama_mevcut_prim_tl")
            fields[name + " mevcut TL"] = v_cur if v_cur is not None else "Veri yok"
        if "ortalama_onerilen_prim_tl" in group:
            v_rec = group.get("ortalama_onerilen_prim_tl")
            fields[name + " önerilen TL"] = v_rec if v_rec is not None else "Veri yok"
        if include_branch_recommendations:
            oneri = group.get("police_onerisi")
            fields[name + " öneri"] = oneri if oneri not in (None, "") else "Veri yok"
        karar = normalize_decision_label(group.get("teminat_karari") or group.get("karar"))
        if karar:
            fields[name + " karar"] = karar
    return fields


def format_decision_distribution(
    karar_ozeti: Optional[Dict[str, Any]],
    *,
    fallback_decision: str = "",
) -> str:
    """İlçe altındaki poliçe karar sayılarını `Artır: X · Koru: Y · Azalt: Z` metnine çevirir."""
    if isinstance(karar_ozeti, dict):
        counts = [(k, int(karar_ozeti.get(k, 0) or 0)) for k in ("artır", "koru", "azalt")]
        if any(cnt > 0 for _, cnt in counts):
            return " · ".join(f"{k.capitalize()}: {cnt}" for k, cnt in counts)
    fb = str(fallback_decision or "").strip()
    return fb.capitalize() if fb else ""


def format_policy_meta_parts(pr: Dict[str, Any]) -> List[str]:
    """Poliçe detayı parantez bilgilerini oluşturur; Kasko'da boş bina yaşını gizler."""
    parts: List[str] = []
    turu = str(pr.get("police_turu") or "").strip().lower()
    yas = str(pr.get("bina_yasi") or "").strip()
    if turu != "kasko" and yas and yas != "—":
        parts.append(f"Bina yaşı: {yas}")
    dep = str(pr.get("deprem_teminati") or "").strip()
    if dep and dep != "—":
        parts.append(f"Deprem teminatı: {dep}")
    return parts


def _sanitize_policy_recommendations(raw_items: Any) -> List[Dict[str, str]]:
    """Poliçe düzeyindeki önerilerden kimlikleri gizleyerek güvenli liste üretir."""
    if not isinstance(raw_items, list):
        return []
    cleaned: List[Dict[str, str]] = []
    for idx, item in enumerate(raw_items, start=1):
        if not isinstance(item, dict):
            continue
        turu = str(item.get("police_turu") or item.get("brans") or "Poliçe").strip()
        karar = normalize_decision_label(item.get("teminat_karari") or item.get("karar"))
        oneri = str(item.get("oneri") or item.get("police_onerisi") or item.get("gerekce") or "").strip()
        girdiler = item.get("girdiler") if isinstance(item.get("girdiler"), dict) else {}
        yas = item.get("bina_yasi") if item.get("bina_yasi") is not None else girdiler.get("bina_yasi")
        if yas is None or str(yas).strip() == "":
            yas_txt = "—"
        else:
            try:
                f_yas = float(yas)
                yas_txt = str(int(round(f_yas))) if f_yas.is_integer() else str(yas).replace(".", ",")
            except (TypeError, ValueError):
                yas_txt = str(yas).strip()
        deprem_var = item.get("deprem_teminati")
        deprem_txt = "Var" if deprem_var is True else ("Yok" if deprem_var is False else "—")
        if not oneri and not karar:
            continue
        cleaned.append(
            {
                "sira": str(idx),
                "police_turu": turu,
                "bina_yasi": yas_txt,
                "deprem_teminati": deprem_txt,
                "karar": karar,
                "neden": str(item.get("neden") or ""),
                "oneri": oneri,
            }
        )
    return cleaned


def _compute_decision_counts(rows: List[Dict[str, Any]], a2_out: Dict[str, Any]) -> Dict[str, int]:
    """Özet alanı için artır / koru / azalt sayılarını hesaplar (#110)."""
    teminat_ozeti = a2_out.get("teminat_ozeti")
    if isinstance(teminat_ozeti, dict):
        return {
            "artır": int(teminat_ozeti.get("artir", teminat_ozeti.get("artır", 0)) or 0),
            "koru": int(teminat_ozeti.get("koru", 0) or 0),
            "azalt": int(teminat_ozeti.get("azalt", 0) or 0),
        }
    explicit = a2_out.get("karar_sayilari")
    if isinstance(explicit, dict):
        return {
            "artır": int(explicit.get("artır", explicit.get("artir", 0)) or 0),
            "koru": int(explicit.get("koru", 0) or 0),
            "azalt": int(explicit.get("azalt", 0) or 0),
        }
    counts = {"artır": 0, "koru": 0, "azalt": 0}
    for row in rows:
        policy_recs = row.get("police_onerileri") or []
        if policy_recs:
            for item in policy_recs:
                k = normalize_decision_label(item.get("karar"))
                if k in counts:
                    counts[k] += 1
        else:
            k = normalize_decision_label(row.get("teminat_karari"))
            if k in counts:
                counts[k] += 1
    return counts


def _build_default_executive_summary(
    rows: List[Dict[str, Any]],
    kapsam_etiketi: str,
    below_one: int,
    equal_one: int,
    above_one: int,
    max_row: Dict[str, Any],
    min_row: Dict[str, Any],
    decision_counts: Dict[str, int],
    referans_ort: Optional[float] = None,
    is_relative_coeff: bool = True,
) -> str:
    """Ajan 3 ayrıca özet sağlamadığında onaylı veriden 3-4 cümlelik yönetici özeti üretir."""
    mean_risk = sum(float(r.get("risk_skoru", 0.0)) for r in rows) / len(rows)
    total_policies = sum(int(r.get("police_sayisi", 0)) for r in rows)
    max_name = f"{max_row['il_anahtari']} / {max_row['ilce']}"
    min_name = f"{min_row['il_anahtari']} / {min_row['ilce']}"
    mean_txt = _fmt_opt(mean_risk, ".2f")
    ref_note = (
        f" (43 ilçelik referans ortalama risk: {_fmt_opt(referans_ort, '.2f')})"
        if is_relative_coeff and referans_ort is not None
        else ""
    )
    if is_relative_coeff:
        sentences = [
            f"Bağımsız denetimden onay alarak tamamlanan bu koşuda {kapsam_etiketi} kapsamında toplam {total_policies} poliçe değerlendirilmiş, ortalama bölge risk skoru {mean_txt}/100{ref_note} olarak hesaplanmıştır.",
            f"En yüksek katsayı {_fmt_opt(float(max_row['prim_katsayisi']), '.2f')} ({max_row['katsayi_aciklama']}) ile {max_name} ilçesinde, en düşük katsayı ise {_fmt_opt(float(min_row['prim_katsayisi']), '.2f')} ({min_row['katsayi_aciklama']}) ile {min_name} ilçesinde gözlenmiştir.",
            f"Değerlendirilen {len(rows)} ilçenin {below_one} adedi 1,00 referansının altında, {equal_one} adedi 1,00 düzeyinde ve {above_one} adedi 1,00 referansının üstünde yer almaktadır.",
        ]
    else:
        sentences = [
            f"Bağımsız denetimden onay alarak tamamlanan bu koşuda {kapsam_etiketi} kapsamında toplam {total_policies} poliçe değerlendirilmiş, ortalama bölge risk skoru {mean_txt}/100 olarak hesaplanmıştır.",
            f"En yüksek risk katsayısı {_fmt_opt(float(max_row['prim_katsayisi']), '.2f')} ile {max_name} ilçesinde, en düşük risk katsayısı ise {_fmt_opt(float(min_row['prim_katsayisi']), '.2f')} ile {min_name} ilçesinde gözlenmiştir.",
        ]
    total_decisions = sum(decision_counts.values())
    if total_decisions > 0:
        sentences.append(
            f"Teminat önerilerinde {decision_counts['artır']} artır, {decision_counts['koru']} koru ve {decision_counts['azalt']} azalt kararı üretilmiştir."
        )
    return " ".join(sentences)


def extract_tr61_display_bundle(record: Dict[str, Any], repo_root: Path) -> Optional[Dict[str, Any]]:
    """
    Onaylı bir TR61 koşusundan arayüz tablosu ve kurumsal PDF üretimi için güvenli özet paket çıkarır.

    - Red veya iptal edilmiş koşularda `None` döndürür.
    - Tehlike/fay/deprem ve koordinat metriklerini Ajan 1 `ilce_tehlike_ozeti` katmanından birleştirir.
    - V3 çıktılarını (`teminat_kararlari`, `teminat_ozeti`, `katsayi_referansi`) bağlar.
    - Poliçe kimliklerini (`police_idleri`) dışarıda bırakır.
    """
    if not isinstance(record, dict) or record.get("status") != "approved":
        return None

    a2_path = _find_latest_step_artifact(record, "ajan2", repo_root)
    if a2_path is None:
        return None
    a2_msg = json.loads(a2_path.read_text(encoding="utf-8"))
    a2_out = (a2_msg.get("payload") or {}).get("output") or {}
    model_name = str(a2_out.get("model") or "")
    if (model_name.startswith("tr61-v2") or model_name.startswith("tr61-v3")) and (
        not record.get("run_id") or record["run_id"] != a2_msg.get("envelope", {}).get("run_id")
    ):
        return None
    if model_name not in ("tr61-v1-taslak", "tr61-v1", "tr61-v2-taslak", "tr61-v2", "tr61-v3-taslak", "tr61-v3"):
        return None

    hazard_by_key: Dict[Tuple[str, str], Dict[str, Any]] = {}
    archive_fetched_at = ""
    earthquake_source_summary: Dict[str, Any] = {}
    a1_path = _find_latest_step_artifact(record, "ajan1", repo_root)
    if a1_path is not None:
        a1_msg = json.loads(a1_path.read_text(encoding="utf-8"))
        if (model_name.startswith("tr61-v2") or model_name.startswith("tr61-v3")) and (
            a1_msg.get("envelope", {}).get("run_id") != record["run_id"]
        ):
            return None
        a1_payload = a1_msg.get("payload") or {}
        archive_fetched_at = str((a1_payload.get("source_ref") or {}).get("fetched_at") or "")
        a1_out = a1_payload.get("output") or {}
        if isinstance(a1_out.get("kaynak_ozeti"), dict):
            earthquake_source_summary = a1_out["kaynak_ozeti"]
        for h in a1_out.get("ilce_tehlike_ozeti") or []:
            if isinstance(h, dict):
                hazard_by_key[(str(h.get("il_anahtari", "")), str(h.get("ilce_anahtari", "")))] = h

    decisions_by_key: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
    for d in a2_out.get("teminat_kararlari") or []:
        if isinstance(d, dict):
            d_key = (str(d.get("il_anahtari", "")), str(d.get("ilce_anahtari", "")))
            decisions_by_key.setdefault(d_key, []).append(d)

    katsayi_ref = a2_out.get("katsayi_referansi") if isinstance(a2_out.get("katsayi_referansi"), dict) else {}
    referans_ort = katsayi_ref.get("ortalama_risk")
    is_relative_coeff = bool(model_name.startswith("tr61-v3") or referans_ort is not None)

    raw_rows = list(a2_out.get("bolge_riskleri") or [])
    joined_rows: List[Dict[str, Any]] = []
    for row in sorted(raw_rows, key=lambda r: float(r.get("risk_skoru", 0)), reverse=True):
        key = (str(row.get("il_anahtari", "")), str(row.get("ilce_anahtari", "")))
        h = hazard_by_key.get(key, {})
        katsayi = float(row.get("prim_katsayisi") if row.get("prim_katsayisi") is not None else row.get("katsayi", 1.0))
        k_yon, k_aciklama = describe_coefficient(katsayi) if is_relative_coeff else ("", "")

        raw_policy_recs = row.get("police_onerileri")
        if raw_policy_recs is None and key in decisions_by_key:
            raw_policy_recs = decisions_by_key[key]
        police_onerileri = _sanitize_policy_recommendations(raw_policy_recs)

        karar_ozeti = {"artır": 0, "koru": 0, "azalt": 0}
        for pr in police_onerileri:
            pk = normalize_decision_label(pr.get("karar"))
            if pk in karar_ozeti:
                karar_ozeti[pk] += 1

        karar_yonu = normalize_decision_label(row.get("teminat_karari") or row.get("karar"))
        if not karar_yonu and sum(karar_ozeti.values()) > 0:
            karar_yonu = max(karar_ozeti, key=lambda k: karar_ozeti[k])

        joined_rows.append(
            {
                **({"v2_ozet": v2_ozet(row, include_branch_recommendations=not model_name.startswith("tr61-v3"))} if "nufus" in row and "branslar" in row else {}),
                "il_anahtari": key[0],
                "ilce_anahtari": key[1],
                "ilce": str(row.get("ilce") or h.get("ilce") or key[1]),
                "police_sayisi": int(row.get("police_sayisi", 0)),
                "risk_skoru": float(row.get("risk_skoru", 0.0)),
                "prim_katsayisi": katsayi,
                "katsayi_yonu": k_yon,
                "katsayi_aciklama": k_aciklama,
                "teminat_karari": karar_yonu,
                "karar_ozeti": karar_ozeti,
                "police_onerisi": str(row.get("police_onerisi") or ""),
                "police_onerileri": police_onerileri,
                "enlem": h.get("enlem") if h.get("enlem") is not None else row.get("enlem"),
                "boylam": h.get("boylam") if h.get("boylam") is not None else row.get("boylam"),
                "pga_475_g": h.get("pga_475_g"),
                "en_yakin_fay_km": h.get("en_yakin_fay_km"),
                "fay_sayisi_25km": h.get("fay_sayisi_25km"),
                "deprem_sayisi": h.get("deprem_sayisi"),
                "son_10_yil_deprem_sayisi": h.get("son_10_yil_deprem_sayisi"),
                "maks_buyukluk": h.get("maks_buyukluk"),
                "ort_buyukluk": h.get("ort_buyukluk"),
                "uretim_zamani": str(row.get("uretim_zamani") or ""),
            }
        )

    kapsam = str(a2_out.get("kapsam") or ("tam-tr61" if len(joined_rows) == 43 else "csv-ilceleri"))
    kapsam_etiketi = (
        f"Tam TR61 ({len(joined_rows)} ilçe)"
        if kapsam == "tam-tr61" and len(joined_rows) == 43
        else f"Seçilen ilçeler ({len(joined_rows)} ilçe)"
    )

    is_custom_csv = bool(record.get("is_custom_csv"))
    if is_custom_csv:
        portfolio_note = "Kullanıcı tarafından yüklenen poliçe CSV portföyü kullanılmıştır (sentetik varsayılmamıştır)."
    else:
        portfolio_note = "Sentetik örnek TR61 portföyü (data/policeler-tr61.csv) kullanılmıştır."
    disclaimer = (
        f"{portfolio_note} Sonuçlar kalibre edilmemiş eğitim amaçlı göreli risk endeksi ve "
        "katsayı değerlendirmesidir; gerçek sigorta fiyat teklifi yerine geçmez."
    )

    hazards_sources = [
        f"{s.get('ad') or s.get('kaynak', 'Kaynak')} ({s.get('fetched_at', '')})"
        for s in (a2_out.get("tehlike_kaynaklari") or [])
        if isinstance(s, dict)
    ]

    decision_counts = _compute_decision_counts(joined_rows, a2_out)
    teminat_ozeti = a2_out.get("teminat_ozeti") if isinstance(a2_out.get("teminat_ozeti"), dict) else {}

    below_one = sum(1 for r in joined_rows if r["katsayi_yonu"] == "altinda")
    equal_one = sum(1 for r in joined_rows if r["katsayi_yonu"] == "esit")
    above_one = sum(1 for r in joined_rows if r["katsayi_yonu"] == "ustunde")
    max_coeff_row = max(joined_rows, key=lambda r: float(r["prim_katsayisi"])) if joined_rows else None
    min_coeff_row = min(joined_rows, key=lambda r: float(r["prim_katsayisi"])) if joined_rows else None

    explicit_exec_summary = (
        record.get("executive_summary")
        or (record.get("final_decision") or {}).get("yonetici_ozeti")
        or a2_out.get("yonetici_ozeti")
        or ""
    )
    if not str(explicit_exec_summary).strip() and joined_rows and max_coeff_row and min_coeff_row:
        explicit_exec_summary = _build_default_executive_summary(
            joined_rows,
            kapsam_etiketi,
            below_one,
            equal_one,
            above_one,
            max_coeff_row,
            min_coeff_row,
            decision_counts,
            referans_ort=float(referans_ort) if referans_ort is not None else None,
            is_relative_coeff=is_relative_coeff,
        )

    return {
        "status": record["status"],
        "run_id": str(record.get("run_id") or ""),
        "session_slug": str(record.get("session_slug") or ""),
        "nufus_kaynagi": (
            raw_rows[0]["nufus"]["kaynak_url"]
            if raw_rows and isinstance(raw_rows[0].get("nufus"), dict)
            else ""
        ),
        "model": model_name or "tr61-v1",
        "is_relative_coeff": is_relative_coeff,
        "kapsam": kapsam,
        "kapsam_etiketi": kapsam_etiketi,
        "is_custom_csv": is_custom_csv,
        "disclaimer": disclaimer,
        "archive_fetched_at": archive_fetched_at,
        "hazard_sources": hazards_sources,
        "earthquake_source_summary": earthquake_source_summary,
        "earthquake_source_lines": format_earthquake_source_lines(earthquake_source_summary),
        "audit_time": str(record.get("finished_at") or ""),
        "decision_reason": str((record.get("final_decision") or {}).get("gerekce") or record.get("status_reason") or ""),
        "executive_summary": str(explicit_exec_summary).strip(),
        "summary_stats": {
            "district_count": len(joined_rows),
            "policy_count": sum(int(r["police_sayisi"]) for r in joined_rows),
            "is_relative_coeff": is_relative_coeff,
            "below_one_count": below_one,
            "equal_one_count": equal_one,
            "above_one_count": above_one,
            "max_coeff": float(max_coeff_row["prim_katsayisi"]) if max_coeff_row else 1.0,
            "max_coeff_label": f"{max_coeff_row['il_anahtari']} / {max_coeff_row['ilce']}" if max_coeff_row else "—",
            "min_coeff": float(min_coeff_row["prim_katsayisi"]) if min_coeff_row else 1.0,
            "min_coeff_label": f"{min_coeff_row['il_anahtari']} / {min_coeff_row['ilce']}" if min_coeff_row else "—",
            "referans_ortalama_risk": float(referans_ort) if referans_ort is not None else None,
            "decision_counts": decision_counts,
            "teminat_ozeti": teminat_ozeti,
        },
        "bar_chart_svg": str(record.get("bar_chart_svg") or a2_out.get("bar_chart_svg") or ""),
        "map_chart_svg": str(record.get("map_chart_svg") or a2_out.get("map_chart_svg") or ""),
        "rows": joined_rows,
    }


def format_earthquake_source_lines(kaynak_ozeti: Optional[Dict[str, Any]]) -> List[str]:
    """Ajan 1 `kaynak_ozeti` sözlüğünden rapor kaynak bölümü için özet satırları üretir (#121)."""
    if not isinstance(kaynak_ozeti, dict) or not kaynak_ozeti:
        return []
    k = kaynak_ozeti.get("kandilli") or {}
    a = kaynak_ozeti.get("afad") or {}
    ortak = kaynak_ozeti.get("iki_kaynakta_ortak")
    toplam = kaynak_ozeti.get("toplam_tekil_kayit")

    def _rng(item: Dict[str, Any]) -> str:
        r = item.get("tarih_araligi_utc") or {}
        lo, hi = r.get("en_eski"), r.get("en_yeni")
        if lo and hi:
            return f"{str(lo)[:10]} – {str(hi)[:10]} UTC"
        return "kayıt yok"

    lines: List[str] = []
    if k or a:
        k_cnt = k.get("ham_tekil_kayit", k.get("arsivdeki_kayit", 0))
        a_cnt = a.get("ham_tekil_kayit", a.get("arsivdeki_kayit", 0))
        parts = [
            f"Kandilli: {k_cnt} kayıt ({_rng(k)})",
            f"AFAD: {a_cnt} kayıt ({_rng(a)})",
        ]
        if ortak is not None:
            parts.append(f"İki kaynakta ortak: {ortak} kayıt")
        if toplam is not None:
            parts.append(f"Tekil toplam: {toplam} kayıt")
        lines.append("Deprem Arşivi Kaynakları: " + " | ".join(parts))

    durum = str(a.get("katalog_durumu") or "")
    if durum in ("failed", "partial", "skipped_robots"):
        hata = str(a.get("katalog_hata") or "").strip()
        if durum == "partial":
            msg = "Uyarı: AFAD Deprem Kataloğu kısmi alındı; eksik yıllar Kandilli verisiyle tamamlandı."
        else:
            msg = "Uyarı: AFAD Deprem Kataloğundan veri alınamadı; Kandilli arşivi ile devam edildi."
        if hata:
            msg += f" ({hata[:140]})"
        lines.append(msg)
    return lines


def _build_earthquake_source_html(kaynak_ozeti: Optional[Dict[str, Any]]) -> str:
    """Kurumsal PDF 'Yöntem, Veri Kaynakları ve Bilgilendirme' bölümü için deprem kaynak tablosu (#121)."""
    if not isinstance(kaynak_ozeti, dict) or not kaynak_ozeti:
        return ""
    k = kaynak_ozeti.get("kandilli") or {}
    a = kaynak_ozeti.get("afad") or {}
    ortak = kaynak_ozeti.get("iki_kaynakta_ortak", 0)
    toplam = kaynak_ozeti.get("toplam_tekil_kayit", 0)
    kural = str(kaynak_ozeti.get("eslestirme_kurali") or "±15 sn ve ±0,25°")
    kural = re.sub(r"(?<=\d)\.(?=\d)", ",", kural)

    def _rng(item: Dict[str, Any]) -> str:
        r = item.get("tarih_araligi_utc") or {}
        lo, hi = r.get("en_eski"), r.get("en_yeni")
        return f"{str(lo)[:10]} – {str(hi)[:10]}" if lo and hi else "—"

    k_cnt = int(k.get("ham_tekil_kayit", k.get("arsivdeki_kayit", 0)))
    a_cnt = int(a.get("ham_tekil_kayit", a.get("arsivdeki_kayit", 0)))
    a_deniz = int(a.get("deniz_elendi") or 0)
    afad_note = (
        f"Karasal TR61 (deniz dışı; {_fmt_int(a_deniz)} açık deniz kaydı hariç)"
        if a_deniz > 0
        else "Karasal TR61 (açık deniz kayıtları hariç)"
    )

    warn_html = ""
    durum = str(a.get("katalog_durumu") or "")
    if durum in ("failed", "partial", "skipped_robots"):
        hata = str(a.get("katalog_hata") or "").strip()
        if durum == "partial":
            w_msg = "AFAD Deprem Kataloğu kısmi çekilebildi; eksik yıllar Kandilli verisiyle sürdürüldü."
        else:
            w_msg = "AFAD Deprem Kataloğundan veri alınamadı; program Kandilli arşivi ile devam etti."
        if hata:
            w_msg += f" ({hata[:140]})"
        warn_html = (
            '<div class="disclaimer-box" style="margin-top:8px; border-left-color:#BF4F26; background:#FDF3EE;">'
            f"<strong>AFAD Katalog Uyarısı:</strong> {html.escape(w_msg)}"
            "</div>"
        )

    return (
        "<p><strong>Deprem Arşivi Kaynak Dağılımı (UTC):</strong></p>"
        '<table style="margin-top:4px; margin-bottom:8px;">'
        "<thead><tr>"
        "<th>Kaynak</th>"
        '<th class="sayi">Kayıt Sayısı</th>'
        "<th>Tarih Aralığı (UTC)</th>"
        "<th>Açıklama</th>"
        "</tr></thead>"
        "<tbody>"
        f"<tr><td>Kandilli (B.Ü. KRDAE-BDTİM)</td><td class='sayi'>{_fmt_int(k_cnt)}</td>"
        f"<td style='white-space:nowrap;'>{html.escape(_rng(k))}</td><td>Tarihsel arşiv (zeqdb) + canlı bülten</td></tr>"
        f"<tr><td>AFAD (Deprem Kataloğu + APIv2)</td><td class='sayi'>{_fmt_int(a_cnt)}</td>"
        f"<td style='white-space:nowrap;'>{html.escape(_rng(a))}</td><td>{html.escape(afad_note)}</td></tr>"
        f"<tr><td>İki kaynakta ortak (tek sayılan)</td><td class='sayi'>{_fmt_int(ortak)}</td>"
        f"<td>—</td><td>Tekilleştirme: {html.escape(kural)} (UTC)</td></tr>"
        f"<tr><td><strong>Birleşik tekil toplam</strong></td><td class='sayi'><strong>{_fmt_int(toplam)}</strong></td>"
        f"<td>—</td><td><strong>Aynı deprem bir kez sayılmıştır</strong></td></tr>"
        "</tbody></table>"
        + warn_html
    )


def _fmt_int(val: Any) -> str:
    """Tam sayıyı binlik noktasıyla yazar (23969 -> 23.969)."""
    if val is None or val == "":
        return "—"
    try:
        return f"{int(val):,}".replace(",", ".")
    except (ValueError, TypeError):
        return str(val)


def format_tr_number(val: Any, fmt: str) -> str:
    """Sayısal değeri Türkçe virgüllü ondalık biçiminde yazar."""
    if val is None or val == "":
        return "—"
    try:
        num = float(str(val).strip().replace(",", ".")) if isinstance(val, str) else float(val)
        if num != num:
            return "—"
        return format(num, fmt).replace(".", ",")
    except (ValueError, TypeError):
        return str(val)


_fmt_opt = format_tr_number


def _coeff_color(yon: str) -> str:
    if yon == "altinda":
        return _MARKA_ANA
    if yon == "ustunde":
        return _MARKA_VURGU
    return _GRI_ORTA


def _infer_relative_coeff(rows: Sequence[Dict[str, Any]], is_relative_coeff: Optional[bool]) -> bool:
    if is_relative_coeff is not None:
        return bool(is_relative_coeff)
    has_dir_key = any("katsayi_yonu" in r for r in rows)
    if has_dir_key:
        return any(r.get("katsayi_yonu") in ("altinda", "esit", "ustunde") for r in rows)
    return True


def generate_coefficient_bar_svg(rows: Sequence[Dict[str, Any]], *, is_relative_coeff: Optional[bool] = None) -> str:
    """İlçelerin risk katsayısı sıralamasını gösteren vektörel SVG çubuk grafik üretir."""
    rel = _infer_relative_coeff(rows, is_relative_coeff)
    _register_marka_matplotlib_fonts()
    if rel:
        try:
            try:
                from .tr61_grafik import katsayi_cubuk_grafigi_svg  # type: ignore
            except ImportError:
                from tr61_grafik import katsayi_cubuk_grafigi_svg  # type: ignore
            return katsayi_cubuk_grafigi_svg(rows, palet=_MARKA_GRAFIK_PALETI)
        except ImportError:
            pass

    ordered = sorted(rows, key=lambda r: float(r.get("prim_katsayisi", 1.0)), reverse=False)
    labels = [f"{r.get('il_anahtari', '')[:3]} / {r.get('ilce', '')}" for r in ordered]
    values = [float(r.get("prim_katsayisi", 1.0)) for r in ordered]
    if rel:
        colors = [_coeff_color(str(r.get("katsayi_yonu") or describe_coefficient(float(r.get("prim_katsayisi", 1.0)))[0])) for r in ordered]
    else:
        colors = [_MARKA_ANA for _ in ordered]

    height_in = max(2.2, min(5.0, 0.112 * len(ordered) + 0.85))
    buf = io.StringIO()
    with rc_context({"font.family": "Source Sans 3", "svg.fonttype": "path"}):
        fig = Figure(figsize=(7.2, height_in), dpi=150)
        ax = fig.add_subplot(111)
        y_pos = list(range(len(ordered)))
        bars = ax.barh(y_pos, values, color=colors, height=0.68, edgecolor="none")
        if rel:
            ax.axvline(1.0, color=_MARKA_KOYU, linestyle="--", linewidth=1.1, label="Referans (1,00)")
        ax.set_yticks(y_pos)
        ax.set_yticklabels(labels, fontsize=6.4 if len(ordered) > 20 else 8.2, color=_GRI_METIN)
        max_val = max(values) if values else 1.5
        ax.set_xlim(0, max(1.35, max_val * 1.14))
        ax.set_xlabel(
            "Katsayı (1,00 = Referans Ortalama)" if rel else "Risk Katsayısı",
            fontsize=8.2,
            color=_GRI_IKINCIL,
        )
        ax.set_title("İlçelere Göre Risk Katsayısı Dağılımı", fontsize=10, fontweight="bold", color=_MARKA_KOYU, pad=8)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        ax.grid(axis="x", linestyle=":", alpha=0.6, color=_GRI_CIZGI)
        for bar, val in zip(bars, values):
            ax.text(
                val + 0.015,
                bar.get_y() + bar.get_height() / 2.0,
                f"{val:.2f}".replace(".", ","),
                va="center",
                ha="left",
                fontsize=6.8 if len(ordered) > 20 else 8.0,
                color=_GRI_METIN,
            )
        fig.tight_layout()
        fig.savefig(buf, format="svg")
    return buf.getvalue()


def generate_tr61_map_svg(rows: Sequence[Dict[str, Any]], *, is_relative_coeff: Optional[bool] = None) -> str:
    """İlçe koordinatları üzerinden vektörel SVG nokta haritası üretir."""
    rel = _infer_relative_coeff(rows, is_relative_coeff)
    _register_marka_matplotlib_fonts()
    if rel:
        try:
            try:
                from .tr61_grafik import tr61_ilce_haritasi_svg  # type: ignore
            except ImportError:
                from tr61_grafik import tr61_ilce_haritasi_svg  # type: ignore
            return tr61_ilce_haritasi_svg(rows, palet=_MARKA_GRAFIK_PALETI)
        except ImportError:
            pass

    pts = [
        r for r in rows
        if r.get("enlem") is not None and r.get("boylam") is not None
    ]
    buf = io.StringIO()
    with rc_context({"font.family": "Source Sans 3", "svg.fonttype": "path"}):
        fig = Figure(figsize=(7.2, 3.05), dpi=150)
        ax = fig.add_subplot(111)
        if not pts:
            ax.text(0.5, 0.5, "İlçe koordinat verisi bulunamadı.", ha="center", va="center", fontsize=9, color=_GRI_IKINCIL)
            ax.set_axis_off()
        else:
            lons = [float(r["boylam"]) for r in pts]
            lats = [float(r["enlem"]) for r in pts]
            if rel:
                colors = [_coeff_color(str(r.get("katsayi_yonu") or describe_coefficient(float(r.get("prim_katsayisi", 1.0)))[0])) for r in pts]
            else:
                colors = [_MARKA_ANA for _ in pts]
            sizes = [max(45, min(210, 40 + float(r.get("risk_skoru", 40.0)) * 2.2)) for r in pts]

            ax.scatter(lons, lats, c=colors, s=sizes, alpha=0.88, edgecolors="#ffffff", linewidths=0.9, zorder=3)
            # Okunabilirliği korumak için en yüksek 2 ve en düşük 2 ilçeyi (az sayılı kapsamda tümünü) etiketle
            if len(pts) <= 6:
                to_label = pts
            else:
                ordered_pts = sorted(pts, key=lambda r: float(r.get("prim_katsayisi", 1.0)))
                to_label = ordered_pts[:2] + ordered_pts[-2:]
            seen_lbl = set()
            for idx_lbl, r in enumerate(to_label):
                lbl_key = (r.get("il_anahtari"), r.get("ilce"))
                if lbl_key in seen_lbl:
                    continue
                seen_lbl.add(lbl_key)
                dy = 6 if idx_lbl % 2 == 0 else -10
                ax.annotate(
                    f"{r.get('ilce', '')} ({float(r.get('prim_katsayisi', 1.0)):.2f})".replace(".", ","),
                    (float(r["boylam"]), float(r["enlem"])),
                    textcoords="offset points",
                    xytext=(6, dy),
                    fontsize=7.2,
                    color=_GRI_METIN,
                    bbox={"boxstyle": "round,pad=0.15", "fc": "#ffffff", "ec": _GRI_CIZGI, "alpha": 0.9},
                    zorder=4,
                )

            min_lon, max_lon = min(lons), max(lons)
            min_lat, max_lat = min(lats), max(lats)
            lon_pad = max(0.35, (max_lon - min_lon) * 0.14)
            lat_pad = max(0.25, (max_lat - min_lat) * 0.18)
            ax.set_xlim(min_lon - lon_pad, max_lon + lon_pad)
            ax.set_ylim(min_lat - lat_pad, max_lat + lat_pad)
            ax.set_xlabel("Boylam (°D)", fontsize=8.0, color=_GRI_IKINCIL)
            ax.set_ylabel("Enlem (°K)", fontsize=8.0, color=_GRI_IKINCIL)
            ax.set_title(
                "TR61 İlçe Koordinat Haritası (Mavi: <1,00 · Gri: 1,00 · Kiremit: >1,00)"
                if rel
                else "TR61 İlçe Koordinat Haritası",
                fontsize=9.6,
                fontweight="bold",
                color=_MARKA_KOYU,
                pad=8,
            )
            ax.grid(True, linestyle=":", alpha=0.55, color=_GRI_CIZGI, zorder=1)
            ax.spines["top"].set_visible(False)
            ax.spines["right"].set_visible(False)
        fig.tight_layout()
        fig.savefig(buf, format="svg")
    return buf.getvalue()


def _font_face_css() -> str:
    """`assets/marka/fonts/` içindeki SIL OFL yazı tiplerini veri URI olarak gömer."""
    rules: List[str] = []
    font_specs = [
        ("Source Sans 3", 400, _MARKA_FONTS_DIR / "SourceSans3-Regular.ttf"),
        ("Source Sans 3", 600, _MARKA_FONTS_DIR / "SourceSans3-Semibold.ttf"),
        ("Source Serif 4", 600, _MARKA_FONTS_DIR / "SourceSerif4-Semibold.ttf"),
    ]
    for family_name, weight, font_path in font_specs:
        if font_path.exists():
            b64 = base64.b64encode(font_path.read_bytes()).decode("ascii")
            rules.append(
                f"""@font-face {{
  font-family: "{family_name}";
  font-weight: {weight};
  font-style: normal;
  src: url("data:font/ttf;base64,{b64}") format("truetype");
}}"""
            )
    return "\n".join(rules)


def _badge_html(text: str, kind: str) -> str:
    styles = {
        "altinda": (_MARKA_ANA_ACIK, _MARKA_ANA, _MARKA_ANA),
        "ustunde": (_MARKA_VURGU_ACIK, _MARKA_VURGU, _MARKA_VURGU),
        "esit": (_GRI_ZEMIN, _GRI_IKINCIL, _GRI_ORTA),
        "artır": (_MARKA_VURGU_ACIK, _MARKA_VURGU, _MARKA_VURGU),
        "koru": (_GRI_ZEMIN, _GRI_IKINCIL, _GRI_ORTA),
        "azalt": (_MARKA_ANA_ACIK, _MARKA_ANA, _MARKA_ANA),
    }
    bg, dot_color, border = styles.get(kind, (_GRI_ZEMIN, _GRI_IKINCIL, _GRI_CIZGI))
    return (
        f'<span style="display:inline-flex;align-items:center;gap:4px;padding:1.5px 6px;border-radius:4px;'
        f'background:{bg};color:{_GRI_METIN};border:1px solid {border};font-weight:600;font-size:8.6pt;white-space:nowrap;">'
        f'<span style="width:6px;height:6px;border-radius:50%;background:{dot_color};display:inline-block;"></span>'
        f"{html.escape(text)}</span>"
    )


def _extract_svg_fragment(svg_text: str) -> str:
    """SVG XML başlığını temizleyip HTML içine güvenle gömülecek <svg> parçasını döndürür."""
    idx = svg_text.find("<svg")
    if idx != -1:
        svg_text = svg_text[idx:]
    return svg_text


def build_tr61_pdf_html(bundle: Dict[str, Any]) -> str:
    """Kurumsal dikey A4 HTML rapor içeriğini (gömülü fontlar ve SVG grafiklerle) üretir."""
    rows: List[Dict[str, Any]] = list(bundle.get("rows") or [])
    stats = bundle.get("summary_stats") or {}
    model_name = str(bundle.get("model") or "")
    if "is_relative_coeff" in stats:
        is_relative_coeff = bool(stats["is_relative_coeff"])
    elif "is_relative_coeff" in bundle:
        is_relative_coeff = bool(bundle["is_relative_coeff"])
    elif model_name:
        is_relative_coeff = model_name.startswith("tr61-v3") or any(
            r.get("katsayi_yonu") in ("altinda", "esit", "ustunde") for r in rows
        )
    else:
        is_relative_coeff = any(r.get("katsayi_yonu") in ("altinda", "esit", "ustunde") for r in rows)

    decision_counts = stats.get("decision_counts") or {"artır": 0, "koru": 0, "azalt": 0}
    has_decisions = any(decision_counts.values()) or any(r.get("teminat_karari") for r in rows)
    has_district_recs = any(str(r.get("police_onerisi") or "").strip() for r in rows)

    report_no = str(bundle.get("session_slug") or bundle.get("run_id") or "TR61-RAPOR")
    audit_date = str(bundle.get("audit_time") or "")[:10] or datetime.now(timezone.utc).strftime("%Y-%m-%d")

    bar_svg = bundle.get("bar_chart_svg") or generate_coefficient_bar_svg(rows, is_relative_coeff=is_relative_coeff)
    map_svg = bundle.get("map_chart_svg") or generate_tr61_map_svg(rows, is_relative_coeff=is_relative_coeff)

    table_rows_html: List[str] = []
    for row in rows:
        k_val = float(row.get("prim_katsayisi", 1.0))
        if is_relative_coeff:
            k_yon = str(row.get("katsayi_yonu") or describe_coefficient(k_val)[0])
            k_aciklama = str(row.get("katsayi_aciklama") or describe_coefficient(k_val)[1])
            coeff_sub_html = f'<div class="sub-note">{html.escape(k_aciklama)}</div>' if k_aciklama else ""
        else:
            k_yon = ""
            coeff_sub_html = ""
        karar_ozeti = row.get("karar_ozeti") or {}
        karar = normalize_decision_label(row.get("teminat_karari"))
        if has_decisions:
            non_zero = [(k, int(karar_ozeti.get(k, 0))) for k in ("artır", "koru", "azalt") if int(karar_ozeti.get(k, 0)) > 0]
            if len(non_zero) > 1:
                karar_cell = (
                    "<td>"
                    + "<div style='display:flex;flex-wrap:wrap;gap:3px;'>"
                    + "".join(_badge_html(f"{k.capitalize()}: {cnt}", k) for k, cnt in non_zero)
                    + "</div></td>"
                )
            elif len(non_zero) == 1:
                k, cnt = non_zero[0]
                karar_cell = f"<td>{_badge_html(f'{k.capitalize()} ({cnt})', k)}</td>"
            elif karar:
                karar_cell = f"<td>{_badge_html(karar.capitalize(), karar)}</td>"
            else:
                karar_cell = "<td>—</td>"
        else:
            karar_cell = ""
        rec_td = f'<td class="rec-cell">{html.escape(str(row.get("police_onerisi") or "").strip() or "—")}</td>' if has_district_recs else ""
        table_rows_html.append(
            "<tr>"
            f"<td><strong>{html.escape(str(row.get('il_anahtari', '')))}</strong><br/>{html.escape(str(row.get('ilce', '')))}</td>"
            f'<td class="sayi">{int(row.get("police_sayisi", 0))}</td>'
            f'<td class="sayi">{_fmt_opt(row.get("risk_skoru"), ".1f")}</td>'
            f'<td class="sayi">{_badge_html(_fmt_opt(k_val, ".2f"), k_yon)}{coeff_sub_html}</td>'
            f"{karar_cell}"
            f'<td class="sayi">{_fmt_opt(row.get("pga_475_g"), ".3f")}</td>'
            f'<td class="sayi">{_fmt_opt(row.get("en_yakin_fay_km"), ".2f")}</td>'
            f'<td class="sayi">{_fmt_int(row.get("deprem_sayisi"))}</td>'
            f'<td class="sayi">{_fmt_opt(row.get("maks_buyukluk"), ".1f")}</td>'
            f"{rec_td}"
            "</tr>"
        )

    decision_th = "<th>Karar</th>" if has_decisions else ""
    rec_th = "<th>Teminat Önerisi</th>" if has_district_recs else ""
    decision_kpi = ""
    if has_decisions:
        t_ozet = stats.get("teminat_ozeti") or {}
        extra_sub = ""
        if t_ozet:
            k_var = int(t_ozet.get("kasko_deprem_teminati_var", 0))
            k_yok = int(t_ozet.get("kasko_deprem_teminati_yok", 0))
            t_dis = int(t_ozet.get("trafik_kapsam_disi", 0))
            extra_sub = f'<div class="kpi-sub">Kasko (var/yok): {k_var}/{k_yok} · Trafik kapsam dışı: {t_dis}</div>'
        decision_kpi = (
            '<div class="kpi-card">'
            '<div class="kpi-label">Teminat Karar Dağılımı</div>'
            f'<div class="kpi-value" style="font-size:10.5pt;font-family:var(--font-metin);">'
            f'{_badge_html("Artır: " + str(decision_counts.get("artır", 0)), "artır")} '
            f'{_badge_html("Koru: " + str(decision_counts.get("koru", 0)), "koru")} '
            f'{_badge_html("Azalt: " + str(decision_counts.get("azalt", 0)), "azalt")}'
            "</div>"
            f"{extra_sub}"
            "</div>"
        )

    branch_cards: List[str] = []
    for row in rows:
        v2 = row.get("v2_ozet") or {}
        policy_recs = row.get("police_onerileri") or []
        parts: List[str] = []
        if v2:
            parts.append(
                f"<strong>2025 Nüfusu:</strong> {_fmt_int(v2.get('2025 nüfusu'))} "
                f"(Katkı: {_fmt_opt(v2.get('Nüfus katkısı (puan)'), '.3f')} puan) &nbsp;·&nbsp; "
                f"<strong>DASK:</strong> {v2.get('DASK adet', 0)} poliçe &nbsp;·&nbsp; "
                f"<strong>Konut:</strong> {v2.get('Konut adet', 0)} poliçe"
            )
            if not is_relative_coeff:
                for bname in ("DASK", "Konut", "İş Yeri"):
                    oneri_txt = v2.get(bname + " öneri")
                    if oneri_txt and oneri_txt != "Veri yok":
                        parts.append(f"<strong>{bname}:</strong> {html.escape(str(oneri_txt))}")
        elif str(row.get("police_onerisi") or "").strip():
            parts.append(html.escape(str(row["police_onerisi"])))

        dist_txt = format_decision_distribution(row.get("karar_ozeti"))
        if dist_txt:
            parts.append(f"<strong>Poliçe kararlarının dağılımı:</strong> {html.escape(dist_txt)}")

        if policy_recs:
            rec_items_list: List[str] = []
            for pr in policy_recs:
                meta = format_policy_meta_parts(pr)
                meta_html = f" ({html.escape(', '.join(meta))})" if meta else ""
                badge = f" {_badge_html(pr['karar'].capitalize(), pr['karar'])}" if pr.get("karar") else ""
                oneri_html = f": {html.escape(pr['oneri'])}" if pr.get("oneri") else ""
                rec_items_list.append(
                    f"<li><strong>{html.escape(pr['police_turu'])}</strong>{meta_html}{badge}{oneri_html}</li>"
                )
            parts.append(f'<ul class="policy-list">{"".join(rec_items_list)}</ul>')

        if parts:
            k_val = float(row.get("prim_katsayisi", 1.0))
            k_yon = str(row.get("katsayi_yonu") or "esit")
            branch_cards.append(
                '<div class="detail-card">'
                '<div class="detail-head">'
                f'<span><strong>{html.escape(str(row["il_anahtari"]))} / {html.escape(str(row["ilce"]))}</strong> '
                f'(Risk: {_fmt_opt(row.get("risk_skoru"), ".1f")}/100)</span>'
                f'<span>{_badge_html("Katsayı " + _fmt_opt(k_val, ".2f"), k_yon)}</span>'
                "</div>"
                f'<div class="detail-body">{"<br/>".join(parts)}</div>'
                "</div>"
            )

    sources_html = "".join(
        f"<li>{html.escape(s)}</li>" for s in (bundle.get("hazard_sources") or [])
    )
    if bundle.get("nufus_kaynagi"):
        sources_html += f'<li>TÜİK ADNKS 2025: <code>{html.escape(str(bundle["nufus_kaynagi"]))}</code></li>'
    if not sources_html:
        sources_html = "<li>TR61 Tarihsel Deprem Arşivi ve Diri Fay / ESHM20 Tehlike Katmanı</li>"
    eq_source_html = _build_earthquake_source_html(bundle.get("earthquake_source_summary"))

    return f"""<!DOCTYPE html>
<html lang="tr">
<head>
<meta charset="utf-8" />
<title>EMİN SİGORTA — Kurumsal Risk ve Katsayı Raporu</title>
<style>
  {_font_face_css()}
  :root {{
    --marka-koyu: {_MARKA_KOYU};
    --marka-ana: {_MARKA_ANA};
    --marka-vurgu: {_MARKA_VURGU};
    --marka-ana-acik: {_MARKA_ANA_ACIK};
    --marka-vurgu-acik: {_MARKA_VURGU_ACIK};
    --gri-metin: {_GRI_METIN};
    --gri-ikincil: {_GRI_IKINCIL};
    --gri-orta: {_GRI_ORTA};
    --gri-cizgi: {_GRI_CIZGI};
    --gri-zemin: {_GRI_ZEMIN};
    --font-baslik: "Source Serif 4", serif;
    --font-metin: "Source Sans 3", sans-serif;
    --boy-rapor-basligi: 25pt;
    --boy-bolum: 15pt;
    --boy-one-cikan: 22pt;
    --boy-metin: 10pt;
    --boy-antet: 9.5pt;
    --boy-tablo: 9pt;
  }}
  @page {{
    size: A4 portrait;
    margin: 22mm 18mm 18mm 18mm;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    font-family: var(--font-metin);
    font-size: var(--boy-metin);
    line-height: 1.45;
    color: var(--gri-metin);
    margin: 0;
    padding: 0;
  }}
  h1, h2, h3, .kpi-value {{
    font-family: var(--font-baslik);
  }}
  th {{
    font-family: var(--font-metin);
  }}
  code {{
    font-family: var(--font-metin);
    font-size: inherit;
  }}
  .cover-banner {{
    border-top: 4px solid var(--marka-koyu);
    border-bottom: 1.5px solid var(--gri-cizgi);
    padding: 14px 0 12px 0;
    margin-bottom: 14px;
  }}
  .cover-eyebrow {{
    font-size: 9pt;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    color: var(--marka-ana);
    font-weight: 600;
    margin-bottom: 4px;
  }}
  .cover-banner h1 {{
    margin: 0 0 8px 0;
    font-size: var(--boy-rapor-basligi);
    line-height: 1.18;
    color: var(--marka-koyu);
  }}
  .cover-meta {{
    font-size: 9.5pt;
    color: var(--gri-ikincil);
  }}
  h2 {{
    font-size: var(--boy-bolum);
    color: var(--marka-koyu);
    border-bottom: 1.5px solid var(--marka-koyu);
    padding-bottom: 4px;
    margin: 14px 0 8px 0;
    page-break-after: avoid;
  }}
  .exec-box {{
    background: var(--gri-zemin);
    border-left: 3.5px solid var(--marka-koyu);
    padding: 11px 14px;
    margin-bottom: 14px;
    font-size: 10pt;
    color: var(--gri-metin);
  }}
  .kpi-grid {{
    display: grid;
    grid-template-columns: repeat(2, 1fr);
    gap: 10px;
    margin-bottom: 14px;
  }}
  .kpi-card {{
    border: 1px solid var(--gri-cizgi);
    border-radius: 4px;
    padding: 10px 12px;
    background: #ffffff;
    break-inside: avoid;
  }}
  .kpi-label {{
    font-size: 9.5pt;
    color: var(--gri-ikincil);
    font-weight: 600;
    margin-bottom: 3px;
  }}
  .kpi-value {{
    font-size: var(--boy-one-cikan);
    font-weight: 600;
    color: var(--marka-koyu);
  }}
  .kpi-sub {{
    font-size: 9.5pt;
    color: var(--gri-ikincil);
    margin-top: 2px;
  }}
  .chart-card {{
    border: 1px solid var(--gri-cizgi);
    border-radius: 4px;
    padding: 8px;
    margin-bottom: 12px;
    background: #ffffff;
    break-inside: avoid;
  }}
  .chart-card svg {{
    width: auto;
    max-width: 100%;
    max-height: 215mm;
    height: auto;
    margin: 0 auto;
    display: block;
  }}
  table {{
    width: 100%;
    border-collapse: collapse;
    font-size: var(--boy-tablo);
    margin-top: 6px;
  }}
  thead {{
    display: table-header-group;
  }}
  tr {{
    break-inside: avoid;
    page-break-inside: avoid;
  }}
  th {{
    background: var(--marka-koyu);
    color: #ffffff;
    padding: 5px 4px;
    text-align: left;
    font-weight: 600;
    border: 1px solid var(--marka-koyu);
  }}
  th.sayi, td.sayi, .sayi {{
    text-align: right;
    font-variant-numeric: tabular-nums lining-nums;
    white-space: nowrap;
  }}
  td {{
    padding: 4.5px 4px;
    border: 1px solid var(--gri-cizgi);
    vertical-align: top;
    color: var(--gri-metin);
  }}
  tbody tr:nth-child(even) td {{
    background: var(--gri-zemin);
  }}
  .sub-note {{
    font-size: 8.5pt;
    color: var(--gri-ikincil);
    margin-top: 2px;
    white-space: normal;
  }}
  .rec-cell {{
    width: 36%;
    white-space: normal;
    word-break: break-word;
    line-height: 1.35;
  }}
  .detail-card {{
    border-top: 1px solid var(--gri-cizgi);
    border-bottom: 1px solid var(--gri-cizgi);
    margin-bottom: 8px;
    break-inside: avoid;
    background: #ffffff;
  }}
  .detail-head {{
    background: var(--gri-zemin);
    padding: 6px 8px;
    display: flex;
    justify-content: space-between;
    align-items: center;
    border-bottom: 1px solid var(--gri-cizgi);
    font-size: 9.8pt;
  }}
  .detail-body {{
    padding: 7px 8px;
    font-size: 9.8pt;
    line-height: 1.42;
  }}
  .policy-list {{
    margin: 4px 0 0 0;
    padding-left: 16px;
  }}
  .method-box {{
    border-top: 1px solid var(--gri-cizgi);
    border-bottom: 1px solid var(--gri-cizgi);
    padding: 10px 4px;
    font-size: 9.5pt;
    break-inside: avoid;
    overflow-wrap: anywhere;
  }}
  .method-box code {{
    overflow-wrap: anywhere;
    word-break: break-all;
  }}
  .disclaimer-box {{
    background: var(--gri-zemin);
    border-left: 3.5px solid var(--marka-vurgu);
    padding: 8px 12px;
    margin-top: 10px;
    font-size: 9.5pt;
    color: var(--gri-metin);
  }}
  .section-break {{
    page-break-before: always;
    break-before: page;
  }}
</style>
</head>
<body>

<div class="cover-banner">
  <div class="cover-eyebrow">EMİN SİGORTA · KURUMSAL AFET RİSKİ RAPORU</div>
  <h1>TR61 İlçe Risk ve Katsayı Değerlendirme Raporu</h1>
  <div class="cover-meta">
    <strong>Tarih:</strong> {html.escape(audit_date)} &nbsp;·&nbsp;
    <strong>Kapsam:</strong> {html.escape(str(bundle.get("kapsam_etiketi") or ""))} &nbsp;·&nbsp;
    <strong>Denetim:</strong> ONAYLANDI &nbsp;·&nbsp;
    <strong>Rapor No:</strong> {html.escape(report_no)}
  </div>
</div>

<h2>Yönetici Özeti</h2>
<div class="exec-box">
  {html.escape(str(bundle.get("executive_summary") or ""))}
</div>

<div class="kpi-grid">
  <div class="kpi-card">
    <div class="kpi-label">Kapsam ve Poliçe Hacmi</div>
    <div class="kpi-value" style="font-size:17pt;">{stats.get("district_count", len(rows))} İlçe · {stats.get("policy_count", 0)} Poliçe</div>
    <div class="kpi-sub">{html.escape(str(bundle.get("kapsam_etiketi") or ""))}</div>
  </div>
  {
    (
      '<div class="kpi-card">'
      '<div class="kpi-label">1,00 Referansına Göre İlçe Dağılımı</div>'
      '<div class="kpi-value" style="font-size:11pt;font-family:var(--font-metin);">'
      f'{_badge_html("Altında: " + str(stats.get("below_one_count", 0)), "altinda")} '
      f'{_badge_html("Eşit: " + str(stats.get("equal_one_count", 0)), "esit")} '
      f'{_badge_html("Üstünde: " + str(stats.get("above_one_count", 0)), "ustunde")}'
      '</div>'
      '<div class="kpi-sub">Referans = 43 ilçenin ortalama riski (1,00)</div>'
      '</div>'
    )
    if is_relative_coeff
    else (
      '<div class="kpi-card">'
      '<div class="kpi-label">Ortalama İlçe Risk Skoru</div>'
      f'<div class="kpi-value" style="color:{_MARKA_KOYU};">{_fmt_opt((sum(float(r.get("risk_skoru", 0.0)) for r in rows) / len(rows)) if rows else 0.0, ".1f")} / 100</div>'
      f'<div class="kpi-sub">Model: {html.escape(model_name or "tr61")}</div>'
      '</div>'
    )
  }
  <div class="kpi-card">
    <div class="kpi-label">En Yüksek Katsayı</div>
    <div class="kpi-value" style="color:{_coeff_color(describe_coefficient(float(stats.get("max_coeff", 1.0)))[0]) if is_relative_coeff else _MARKA_KOYU};">{_fmt_opt(stats.get("max_coeff", 1.0), ".2f")}</div>
    <div class="kpi-sub">{html.escape(str(stats.get("max_coeff_label", "—")))}</div>
  </div>
  <div class="kpi-card">
    <div class="kpi-label">En Düşük Katsayı</div>
    <div class="kpi-value" style="color:{_coeff_color(describe_coefficient(float(stats.get("min_coeff", 1.0)))[0]) if is_relative_coeff else _MARKA_KOYU};">{_fmt_opt(stats.get("min_coeff", 1.0), ".2f")}</div>
    <div class="kpi-sub">{html.escape(str(stats.get("min_coeff_label", "—")))}</div>
  </div>
  {decision_kpi}
</div>

<h2 class="section-break">Bölgesel Katsayı Grafikleri</h2>
<div class="chart-card">
  {_extract_svg_fragment(bar_svg)}
</div>
<div class="chart-card">
  {_extract_svg_fragment(map_svg)}
</div>

<h2 class="section-break">İlçe Risk, Katsayı ve Tehlike Tablosu</h2>
<table>
  <thead>
    <tr>
      <th>İl / İlçe</th>
      <th class="sayi">Pol.</th>
      <th class="sayi">Risk</th>
      <th class="sayi">Katsayı</th>
      {decision_th}
      <th class="sayi">PGA (g)</th>
      <th class="sayi">Fay (km)</th>
      <th class="sayi">Deprem</th>
      <th class="sayi">Maks. M</th>
      {rec_th}
    </tr>
  </thead>
  <tbody>
    {"".join(table_rows_html)}
  </tbody>
</table>

<h2>İlçe Bazlı Nüfus, Branş ve Tam Teminat Önerileri</h2>
{"".join(branch_cards) if branch_cards else '<p>Detay öneri kaydı bulunmamaktadır.</p>'}

<h2>Yöntem, Veri Kaynakları ve Bilgilendirme</h2>
<div class="method-box">
  <p><strong>Model Sürümü:</strong> <code>{html.escape(str(bundle.get("model") or ""))}</code> &nbsp;·&nbsp;
     <strong>Oturum / Run ID:</strong> <code>{html.escape(str(bundle.get("run_id") or ""))}</code> &nbsp;·&nbsp;
     <strong>Denetim Zamanı (UTC):</strong> <code style="white-space:nowrap;">{html.escape(str(bundle.get("audit_time") or ""))}</code></p>
  <p><strong>Veri Kaynakları:</strong></p>
  <ul>
    {sources_html}
  </ul>
  {eq_source_html}
  <div class="disclaimer-box">
    <strong>Bilgilendirme:</strong> {html.escape(str(bundle.get("disclaimer") or ""))}
  </div>
</div>

</body>
</html>
"""


def _render_html_to_pdf_bytes(html_text: str, bundle: Dict[str, Any]) -> bytes:
    """HTML içeriğini Playwright Chromium kullanarak dikey A4 PDF baytlarına dönüştürür."""
    report_no = html.escape(str(bundle.get("session_slug") or bundle.get("run_id", "")[:12] or "TR61"))
    logo_yatay_svg = _load_svg_file(_LOGO_YATAY_FILE, "Emin Sigorta")
    # Antette logo-yatay.svg ~10mm yüksekliğinde
    logo_yatay_sized = logo_yatay_svg.replace("<svg ", '<svg style="height:10mm;width:auto;display:block;" ', 1)
    # Antet ve altlık ayrı bir belgede çizilir, sayfanın yazı tiplerini görmez; bu yüzden burada da gömülür.
    font_style = f"<style>{_font_face_css()}</style>"
    header_tpl = f"""{font_style}<div style="width:100%;padding:0 18mm 4px 18mm;font-family:'Source Sans 3',sans-serif;font-size:9.5pt;color:{_MARKA_KOYU};border-bottom:1.5px solid {_MARKA_KOYU};display:flex;align-items:center;justify-content:space-between;">
  <div>{logo_yatay_sized}</div>
  <span style="color:{_GRI_IKINCIL};font-size:9pt;">TR61 Afet Riski ve Katsayı Raporu</span>
</div>"""
    footer_tpl = f"""{font_style}<div style="width:100%;box-sizing:border-box;padding:4px 18mm 0 18mm;font-family:'Source Sans 3',sans-serif;font-size:9.5pt;color:{_GRI_IKINCIL};border-top:1px solid {_GRI_CIZGI};display:flex;align-items:center;justify-content:space-between;gap:10px;white-space:nowrap;">
  <span style="white-space:nowrap;">MAKÜ VBA II · Grup D · Eğitim amaçlıdır</span>
  <span style="white-space:nowrap;">Rapor No: {report_no} &nbsp;|&nbsp; Sayfa <span class="pageNumber"></span> / <span class="totalPages"></span></span>
</div>"""

    def _run_playwright() -> bytes:
        return _render_pdf_from_strings(html_text, header_tpl, footer_tpl)

    # Streamlit gibi çalışan asyncio döngüsü içindeysek Sync API çakışmasını önlemek için ayrı iş parçacığında çalıştır
    try:
        asyncio.get_running_loop()
        in_running_loop = True
    except RuntimeError:
        in_running_loop = False

    try:
        if not in_running_loop:
            return _run_playwright()

        box: Dict[str, Any] = {}

        def _worker() -> None:
            try:
                box["pdf"] = _run_playwright()
            except BaseException as exc:  # pragma: no cover
                box["error"] = exc

        t = threading.Thread(target=_worker, daemon=True)
        t.start()
        t.join()
        if "error" in box:
            raise box["error"]
        return box["pdf"]
    except NotImplementedError:
        # Windows'ta Streamlit/Tornado süreç genelinde SelectorEventLoopPolicy ayarladığında
        # Playwright alt süreci için temiz ProactorEventLoop'lu yardımcı süreç kullan.
        if sys.platform != "win32":
            raise
        return _render_pdf_via_subprocess(html_text, header_tpl, footer_tpl)


def _render_pdf_from_strings(html_text: str, header_tpl: str, footer_tpl: str) -> bytes:
    with tempfile.NamedTemporaryFile("w", suffix=".html", encoding="utf-8", delete=False) as tf:
        tf.write(html_text)
        html_file = Path(tf.name)
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                page = browser.new_page()
                page.goto(html_file.as_uri(), wait_until="load")
                return page.pdf(
                    format="A4",
                    landscape=False,
                    print_background=True,
                    display_header_footer=True,
                    header_template=header_tpl,
                    footer_template=footer_tpl,
                    margin={"top": "22mm", "right": "18mm", "bottom": "18mm", "left": "18mm"},
                )
            finally:
                browser.close()
    finally:
        try:
            os.unlink(html_file)
        except OSError:
            pass


def _render_pdf_via_subprocess(html_text: str, header_tpl: str, footer_tpl: str) -> bytes:
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        payload_path = tmp_path / "pdf_payload.json"
        out_pdf_path = tmp_path / "out.pdf"
        payload_path.write_text(
            json.dumps({"html": html_text, "header": header_tpl, "footer": footer_tpl}, ensure_ascii=False),
            encoding="utf-8",
        )
        subprocess.run(
            [sys.executable, str(Path(__file__).resolve()), "--pdf-worker", str(payload_path), str(out_pdf_path)],
            check=True,
        )
        return out_pdf_path.read_bytes()


def generate_tr61_district_pdf(bundle: Dict[str, Any]) -> bytes:
    """
    Onaylı TR61 ilçe özet paketinden antetli, logolu ve SVG grafikli dikey A4 Türkçe PDF üretir.
    """
    if not isinstance(bundle, dict) or bundle.get("status") != "approved":
        raise ValueError("Nihai PDF yalnızca Ajan 3 onaylı koşular için oluşturulabilir.")
    rows = bundle.get("rows") or []
    if not rows:
        raise ValueError("PDF oluşturmak için onaylı ilçe satırı bulunamadı.")

    html_text = build_tr61_pdf_html(bundle)
    return _render_html_to_pdf_bytes(html_text, bundle)


if __name__ == "__main__" and len(sys.argv) == 4 and sys.argv[1] == "--pdf-worker":
    _payload = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
    Path(sys.argv[3]).write_bytes(
        _render_pdf_from_strings(_payload["html"], _payload["header"], _payload["footer"])
    )
