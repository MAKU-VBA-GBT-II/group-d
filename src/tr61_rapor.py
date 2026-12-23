#!/usr/bin/env python3
"""
EMİN SİGORTA (Grup D) — TR61 Portföy Kapsamı, Ekran Özeti ve Çok Sayfalı PDF Rapor Üreticisi.

`docs/tr61-raporlama-sozlesmesi.md` kurallarına uygun olarak:
- Örnek portföy veya yüklenen kullanıcı CSV'sini doğrular ve il/ilçe filtresi uygular,
- Ajan 2 ilçe risk/prim sonuçlarını Ajan 1 `ilce_tehlike_ozeti` katmanıyla birleştirir,
- Yalnızca Ajan 3 `onay` kararlı koşular için çok sayfalı, tekrarlayan başlıklı Türkçe UTF-8 PDF üretir,
- Red veya iptal durumlarında nihai PDF üretmez; genel PDF'de poliçe kimlikleri veya kişisel veri yayımlamaz.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import textwrap
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from matplotlib import rc_context
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.figure import Figure
from matplotlib.patches import Rectangle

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
    "prim_tutari",
}

TR61_EXPECTED_KEYS = {
    (il_anahtari_uret(il), il_anahtari_uret(ilce))
    for il, ilceler in TR61_IL_ILCE_REHBERI.items()
    for ilce in ilceler
}

_PDF_HEADER_COLS = [
    ("İl", 0.085, "left"),
    ("İlçe", 0.115, "left"),
    ("Pol.", 0.045, "right"),
    ("Risk", 0.050, "right"),
    ("Katsayı", 0.060, "right"),
    ("Mevcut Ort. TL", 0.105, "right"),
    ("Önerilen Ort. TL", 0.115, "right"),
    ("PGA (g)", 0.060, "right"),
    ("Fay (km)", 0.065, "right"),
    ("Deprem", 0.060, "right"),
    ("Maks. M", 0.060, "right"),
    ("Teminat Önerisi", 0.180, "left"),
]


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
        groups = validate_policies(rows, TR61_EXPECTED_KEYS, allow_subset=True)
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
        groups = validate_policies(rows, TR61_EXPECTED_KEYS, allow_subset=True)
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

    return {
        "csv_path": target_csv,
        "allow_subset": allow_subset,
        "district_keys": district_keys,
        "policy_count": len(rows),
        "scope_label": scope_label,
        "is_custom_csv": is_custom_csv,
    }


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


def v2_ozet(row):
    n = row["nufus"]
    fields = {"2025 nüfusu": n["deger"], "Nüfus katkısı (puan)": round(n["risk_katkisi"], 3)}
    for name in ("DASK", "Konut"):
        group = row["branslar"][name.lower()]
        fields[name + " adet"] = group["police_sayisi"]
        for label, key in ((" mevcut TL", "ortalama_mevcut_prim_tl"),
                           (" önerilen TL", "ortalama_onerilen_prim_tl"),
                           (" öneri", "police_onerisi")):
            fields[name + label] = group[key] if group[key] is not None else "Veri yok"
    return fields


def brans_sayfasi(pdf, rows, page, total, bundle):
    fig = Figure(figsize=(11.69, 8.27))
    fig.text(.04, .92, "DASK ve Konut  /  İlçe bazında ortalama primler", fontsize=17, color="#123558")
    fig.text(.04, .875, "TÜİK ADNKS 2025   ·   Nüfus katkısı en fazla 10 puandır.   ·   Tutarlar TL cinsindendir.", fontsize=10)
    fig.text(.04, .847, bundle["nufus_kaynagi"], fontsize=7, color="#425569")
    columns = (.04, .205, .285, .355, .433, .455)
    for x, label in zip(columns, ("İl / İlçe", "Branş", "Adet", "Mevcut", "Önerilen", "Teminat önerisi")):
        fig.text(x, .815, label, ha="right" if x in columns[2:5] else "left", fontsize=9, weight="bold")
    for i, row in enumerate(rows):
        y = .765 - i * .096
        fields = row["v2_ozet"]
        fig.text(.04, y, row["il_anahtari"] + " / " + row["ilce"], fontsize=8, weight="bold")
        fig.text(.04, y-.032, f'{fields["2025 nüfusu"]} kişi · {fields["Nüfus katkısı (puan)"]:.3f} puan', fontsize=8)
        for j, name in enumerate(("DASK", "Konut")):
            line = y - j * .032
            fig.text(.205, line, name, fontsize=8)
            for x, suffix in zip(columns[2:5], (" adet", " mevcut TL", " önerilen TL")):
                v = fields[name + suffix]
                fig.text(x, line, f"{v:.2f}" if isinstance(v, float) else str(v), ha="right", fontsize=8)
            fig.text(.455, line, fields[name + " öneri"], fontsize=8)
    fig.text(.04, .055, f'{bundle["kapsam_etiketi"]}   ·   Eğitim amaçlı tahminlerdir. Gerçek fiyat teklifi değildir.', fontsize=9)
    fig.text(.96, .055, f"Sayfa {page} / {total}", ha="right", fontsize=9)
    pdf.savefig(fig)


def extract_tr61_display_bundle(record: Dict[str, Any], repo_root: Path) -> Optional[Dict[str, Any]]:
    """
    Onaylı bir TR61 koşusundan arayüz tablosu ve PDF üretimi için güvenli özet paket çıkarır.

    - Red veya iptal edilmiş koşularda `None` döndürür.
    - Tehlike/fay/deprem metriklerini Ajan 1 `ilce_tehlike_ozeti` katmanından birleştirir.
    - Poliçe kimliklerini (`police_idleri`) ve kişisel alanları dışarıda bırakır.
    """
    if not isinstance(record, dict) or record.get("status") != "approved":
        return None

    a2_path = _find_latest_step_artifact(record, "ajan2", repo_root)
    if a2_path is None:
        return None
    a2_msg = json.loads(a2_path.read_text(encoding="utf-8"))
    a2_out = (a2_msg.get("payload") or {}).get("output") or {}
    if a2_out.get("model") == "tr61-v2-taslak" and (
        not record.get("run_id") or record["run_id"] != a2_msg.get("envelope", {}).get("run_id")
    ):
        return None
    if a2_out.get("model") not in ("tr61-v1-taslak", "tr61-v2-taslak"):
        return None

    hazard_by_key: Dict[Tuple[str, str], Dict[str, Any]] = {}
    archive_fetched_at = ""
    a1_path = _find_latest_step_artifact(record, "ajan1", repo_root)
    if a1_path is not None:
        a1_msg = json.loads(a1_path.read_text(encoding="utf-8"))
        if a2_out["model"] == "tr61-v2-taslak" and a1_msg.get("envelope", {}).get("run_id") != record["run_id"]:
            return None
        a1_payload = a1_msg.get("payload") or {}
        archive_fetched_at = str((a1_payload.get("source_ref") or {}).get("fetched_at") or "")
        a1_out = a1_payload.get("output") or {}
        for h in a1_out.get("ilce_tehlike_ozeti") or []:
            if isinstance(h, dict):
                hazard_by_key[(str(h.get("il_anahtari", "")), str(h.get("ilce_anahtari", "")))] = h

    raw_rows = list(a2_out.get("bolge_riskleri") or [])
    joined_rows: List[Dict[str, Any]] = []
    for row in sorted(raw_rows, key=lambda r: float(r.get("risk_skoru", 0)), reverse=True):
        key = (str(row.get("il_anahtari", "")), str(row.get("ilce_anahtari", "")))
        h = hazard_by_key.get(key, {})
        joined_rows.append({
            **({"v2_ozet": v2_ozet(row)} if a2_out["model"] == "tr61-v2-taslak" else {}),
            "il_anahtari": key[0],
            "ilce_anahtari": key[1],
            "ilce": str(row.get("ilce") or h.get("ilce") or key[1]),
            "police_sayisi": int(row.get("police_sayisi", 0)),
            "risk_skoru": float(row.get("risk_skoru", 0.0)),
            "prim_katsayisi": float(row.get("prim_katsayisi", 1.0)),
            "ortalama_mevcut_prim_tl": float(row.get("ortalama_mevcut_prim_tl", 0.0)),
            "ortalama_onerilen_prim_tl": float(row.get("ortalama_onerilen_prim_tl", 0.0)),
            "police_onerisi": str(row.get("police_onerisi") or ""),
            "pga_475_g": h.get("pga_475_g"),
            "en_yakin_fay_km": h.get("en_yakin_fay_km"),
            "fay_sayisi_25km": h.get("fay_sayisi_25km"),
            "deprem_sayisi": h.get("deprem_sayisi"),
            "son_10_yil_deprem_sayisi": h.get("son_10_yil_deprem_sayisi"),
            "maks_buyukluk": h.get("maks_buyukluk"),
            "ort_buyukluk": h.get("ort_buyukluk"),
            "uretim_zamani": str(row.get("uretim_zamani") or ""),
        })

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
        "TL tahminidir; gerçek sigorta fiyat teklifi yerine geçmez."
    )

    hazards_sources = [
        f"{s.get('ad') or s.get('kaynak', 'Kaynak')} ({s.get('fetched_at', '')})"
        for s in (a2_out.get("tehlike_kaynaklari") or [])
        if isinstance(s, dict)
    ]

    return {
        "status": record["status"],
        "run_id": str(record.get("run_id") or ""),
        "session_slug": str(record.get("session_slug") or ""),
        "nufus_kaynagi": raw_rows[0]["nufus"]["kaynak_url"] if raw_rows and a2_out["model"] == "tr61-v2-taslak" else "",
        "model": str(a2_out.get("model") or "tr61-v1-taslak"),
        "kapsam": kapsam,
        "kapsam_etiketi": kapsam_etiketi,
        "is_custom_csv": is_custom_csv,
        "disclaimer": disclaimer,
        "archive_fetched_at": archive_fetched_at,
        "hazard_sources": hazards_sources,
        "audit_time": str(record.get("finished_at") or ""),
        "decision_reason": str((record.get("final_decision") or {}).get("gerekce") or record.get("status_reason") or ""),
        "rows": joined_rows,
    }


def _fmt_opt(val: Any, fmt: str) -> str:
    if val is None or val == "":
        return "—"
    try:
        return format(val, fmt)
    except (ValueError, TypeError):
        return str(val)


def generate_tr61_district_pdf(bundle: Dict[str, Any]) -> bytes:
    """
    Onaylı TR61 ilçe özet paketinden çok sayfalı, tekrarlayan başlıklı Türkçe UTF-8 PDF üretir.
    """
    if not isinstance(bundle, dict) or bundle.get("status") != "approved":
        raise ValueError("Nihai PDF yalnızca Ajan 3 onaylı koşular için oluşturulabilir.")
    rows = bundle.get("rows") or []
    if not rows:
        raise ValueError("PDF oluşturmak için onaylı ilçe satırı bulunamadı.")

    buf = io.BytesIO()
    rows_per_first_page = 12
    rows_per_next_page = 18

    chunks: List[List[Dict[str, Any]]] = []
    chunks.append(rows[:rows_per_first_page])
    idx = rows_per_first_page
    while idx < len(rows):
        chunks.append(rows[idx : idx + rows_per_next_page])
        idx += rows_per_next_page

    details = [rows[i:i+7] for i in range(0, len(rows), 7)] if bundle.get("model") == "tr61-v2-taslak" else []
    total_pages = len(chunks) + len(details)
    left_margin = 0.035
    right_margin = 0.965
    usable_width = right_margin - left_margin

    with rc_context({"pdf.fonttype": 42}), PdfPages(buf) as pdf:
        for page_no, page_rows in enumerate(chunks, start=1):
            fig = Figure(figsize=(11.69, 8.27), dpi=150)
            ax = fig.add_axes([0.0, 0.0, 1.0, 1.0])
            ax.set_axis_off()
            ax.set_xlim(0.0, 1.0)
            ax.set_ylim(0.0, 1.0)

            y = 0.945
            if page_no == 1:
                ax.text(
                    left_margin,
                    y,
                    "EMİN SİGORTA — TR61 İlçe Risk ve Dinamik Prim Raporu",
                    fontsize=14,
                    fontweight="bold",
                    fontfamily="DejaVu Sans",
                    color="#0f172a",
                    va="top",
                )
                y -= 0.036
                sources_line = ", ".join(bundle.get("hazard_sources") or []) or "TR61 Tarihsel Arşiv ve Tehlike Katmanı"
                meta_lines = [
                    f"Denetim Durumu: ONAYLANDI   |   Model: {bundle.get('model')}   |   Kapsam: {bundle.get('kapsam_etiketi')}",
                    f"Oturum / Run ID: {bundle.get('run_id')}   |   Denetim Zamanı (UTC): {bundle.get('audit_time')}",
                    f"Veri Kaynakları: {sources_line}" + (f"   |   Arşiv Çekimi: {bundle.get('archive_fetched_at')}" if bundle.get("archive_fetched_at") else ""),
                ]
                for ml in meta_lines:
                    for wrapped in textwrap.wrap(ml, width=130):
                        ax.text(left_margin, y, wrapped, fontsize=8.2, fontfamily="DejaVu Sans", color="#334155", va="top")
                        y -= 0.022

                y -= 0.006
                disclaimer_lines = textwrap.wrap("Uyarı: " + str(bundle.get("disclaimer") or ""), width=132)
                box_h = 0.016 + len(disclaimer_lines) * 0.021
                ax.add_patch(
                    Rectangle(
                        (left_margin, y - box_h),
                        usable_width,
                        box_h,
                        facecolor="#fef3c7",
                        edgecolor="#f59e0b",
                        linewidth=0.8,
                    )
                )
                dy = y - 0.008
                for dl in disclaimer_lines:
                    ax.text(left_margin + 0.008, dy, dl, fontsize=8.0, fontfamily="DejaVu Sans", color="#78350f", va="top")
                    dy -= 0.021
                y -= box_h + 0.020
            else:
                ax.text(
                    left_margin,
                    y,
                    f"EMİN SİGORTA — TR61 İlçe Risk ve Dinamik Prim Raporu ({bundle.get('kapsam_etiketi')})",
                    fontsize=11,
                    fontweight="bold",
                    fontfamily="DejaVu Sans",
                    color="#0f172a",
                    va="top",
                )
                y -= 0.036

            # Repeating table header on every page
            header_h = 0.034
            ax.add_patch(
                Rectangle(
                    (left_margin, y - header_h),
                    usable_width,
                    header_h,
                    facecolor="#1e293b",
                    edgecolor="#1e293b",
                )
            )
            cx = left_margin
            for col_title, col_w, align in _PDF_HEADER_COLS:
                w_abs = col_w * usable_width
                tx = (cx + 0.004) if align == "left" else (cx + w_abs - 0.004)
                ax.text(
                    tx,
                    y - header_h / 2.0,
                    col_title,
                    fontsize=7.6,
                    fontweight="bold",
                    fontfamily="DejaVu Sans",
                    color="#ffffff",
                    va="center",
                    ha=align,
                )
                cx += w_abs
            y -= header_h

            row_h = 0.041
            for r_idx, row in enumerate(page_rows):
                bg = "#f8fafc" if r_idx % 2 == 0 else "#ffffff"
                ax.add_patch(
                    Rectangle(
                        (left_margin, y - row_h),
                        usable_width,
                        row_h,
                        facecolor=bg,
                        edgecolor="#e2e8f0",
                        linewidth=0.5,
                    )
                )
                oneri_text = "\n".join(textwrap.wrap(str(row.get("police_onerisi") or ""), width=26)[:2])
                vals = [
                    str(row.get("il_anahtari", "")),
                    str(row.get("ilce", "")),
                    str(row.get("police_sayisi", "")),
                    _fmt_opt(row.get("risk_skoru"), ".1f"),
                    _fmt_opt(row.get("prim_katsayisi"), ".2f"),
                    _fmt_opt(row.get("ortalama_mevcut_prim_tl"), ",.2f"),
                    _fmt_opt(row.get("ortalama_onerilen_prim_tl"), ",.2f"),
                    _fmt_opt(row.get("pga_475_g"), ".3f"),
                    _fmt_opt(row.get("en_yakin_fay_km"), ".2f"),
                    _fmt_opt(row.get("deprem_sayisi"), "d"),
                    _fmt_opt(row.get("maks_buyukluk"), ".1f"),
                    oneri_text,
                ]
                cx = left_margin
                for (_, col_w, align), val in zip(_PDF_HEADER_COLS, vals):
                    w_abs = col_w * usable_width
                    tx = (cx + 0.004) if align == "left" else (cx + w_abs - 0.004)
                    ax.text(
                        tx,
                        y - row_h / 2.0,
                        val,
                        fontsize=7.3,
                        fontfamily="DejaVu Sans",
                        color="#0f172a",
                        va="center",
                        ha=align,
                    )
                    cx += w_abs
                y -= row_h

            ax.text(
                left_margin,
                0.032,
                f"EMİN SİGORTA (Grup D) · Run: {bundle.get('run_id', '')[:8]} · Kapsam: {bundle.get('kapsam_etiketi')}",
                fontsize=7.5,
                fontfamily="DejaVu Sans",
                color="#64748b",
            )
            ax.text(
                right_margin,
                0.032,
                f"Sayfa {page_no} / {total_pages}",
                fontsize=7.5,
                fontfamily="DejaVu Sans",
                color="#64748b",
                ha="right",
            )
            pdf.savefig(fig)
        for page, group in enumerate(details, len(chunks) + 1):
            brans_sayfasi(pdf, group, page, total_pages, bundle)

    return buf.getvalue()
