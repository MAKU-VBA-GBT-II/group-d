#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
EMİN SİGORTA (Grup D) — TR61 Kurumsal PDF Rapor Grafikleri (SVG) (#113)
Yazar: Mehmet Emin EMEK (Ajan 1 / Grafikler)

HTML/CSS + Playwright PDF şablonuna doğrudan gömülebilen, yakınlaştırıldığında
bozulmayan vektörel SVG grafikler üretir:
1. `katsayi_cubuk_grafigi_svg`: İlçeleri katsayıya göre sıralayan, 1,00 referans
   çizgili ve 1'in altı/üstü ayrı renkli yatay çubuk grafik.
2. `tr61_ilce_haritasi_svg`: TR61 ilçe koordinatlarından (WGS84) oluşturulan,
   1'in altı/üstü ayrı renkli ve çakışmasız etiketli nokta haritası.

Hem tam TR61 (43 ilçe) hem de il/tek ilçe alt kapsamlarıyla düzeni bozulmadan çalışır.
"""

from __future__ import annotations

import argparse
import io
import json
import math
import sys
from pathlib import Path
from typing import Any, Mapping, Sequence

from matplotlib import rc_context
from matplotlib.backends.backend_svg import FigureCanvasSVG
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from matplotlib.patches import Patch

_SRC_DIR = Path(__file__).resolve().parent
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from ajan1_tehlike import TR61_DISTRICT_CATALOG, TR61_DISTRICTS_BY_KEY  # noqa: E402
from ajan1_toplayici import normalize_il_anahtari  # noqa: E402


DEFAULT_RAPOR_PALETI: dict[str, Any] = {
    "ana": "#1B365D",           # Kurumsal lacivert (başlık, referans çizgisi)
    "vurgu": "#0F766E",         # Kurumsal petrol vurgu
    "alt": "#1E7F5C",           # Katsayı < 1,00 (ortalamanın altı — güvenli/azalt)
    "orta": "#64748B",          # Katsayı = 1,00 (ortalama düzeyde — koru)
    "ust": "#C0392B",           # Katsayı > 1,00 (ortalamanın üstü — artır)
    "metin": "#1E293B",         # Ana gövde metni
    "ikincil_metin": "#475569", # Alt başlık ve eksen etiketleri
    "izgara": "#E2E8F0",        # İnce kılavuz çizgisi
    "yuzey": "#F8FAFC",         # Harita / grafik arka yüzey tonu
    "arka_plan": "#FFFFFF",     # Sayfa zemini
    "sinir": "#CBD5E1",         # Çerçeve / bağlam noktası
    "yazi_tipi": ["Source Sans 3", "IBM Plex Sans", "Inter", "DejaVu Sans"],
}

# PDF'te grafiğe kalan genişlik (A4 − kenar boşlukları − kart dolgusu). Grafik bu genişlikte çizilir ki
# şablon küçültmesin ve punto değerleri sayfada olduğu gibi kalsın.
GRAFIK_GENISLIK_INC = 6.65
AZAMI_YUKSEKLIK_INC = 8.45  # 215 mm sınırının altında
HARITA_PUNTO = 8.0  # 43 ilçelik haritada etiket boyu

_PROVINCE_LABEL_POS: dict[str, tuple[float, float]] = {
    "ANTALYA": (31.38, 36.42),
    "BURDUR": (29.28, 38.00),
    "ISPARTA": (32.05, 38.30),
}


def merge_palette(palet: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Varsayılan kurumsal paleti isteğe bağlı tasarım notu renkleriyle birleştirir."""
    merged = dict(DEFAULT_RAPOR_PALETI)
    if palet:
        for key, value in palet.items():
            if value is not None:
                merged[key] = value
    return merged


def _tr_num(val: float, decimals: int = 2) -> str:
    return f"{val:.{decimals}f}".replace(".", ",")


def _tr_pct_delta(katsayi: float) -> str:
    pct = round((katsayi - 1.0) * 100)
    if pct == 0:
        return "Ort."
    sign = "+" if pct > 0 else "-"
    return f"{sign}%{abs(pct)}"


def classify_coefficient(katsayi: float) -> str:
    """Katsayıyı iki ondalık yuvarlamayla 1,00 referansına göre sınıflandırır."""
    rounded = round(float(katsayi), 2)
    if rounded < 1.0:
        return "alt"
    if rounded > 1.0:
        return "ust"
    return "orta"


def normalize_chart_rows(ilce_verileri: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """
    Ajan 2 `bolge_riskleri`, rapor özeti veya ham ilçe listesini grafik için
    ortak formata normalleştirir; eksik koordinat ve Türkçe il/ilçe adlarını
    TR61 resmi kataloğundan tamamlar.
    """
    rows: list[dict[str, Any]] = []
    for idx, raw in enumerate(ilce_verileri):
        if not isinstance(raw, Mapping):
            raise ValueError(f"ilce_verileri[{idx}] sözlük olmalıdır.")
        katsayi_raw = raw.get("prim_katsayisi", raw.get("katsayi"))
        if isinstance(katsayi_raw, bool) or katsayi_raw is None:
            raise ValueError(f"ilce_verileri[{idx}] prim_katsayisi eksik.")
        katsayi = float(katsayi_raw)
        if not math.isfinite(katsayi) or katsayi <= 0:
            raise ValueError(f"ilce_verileri[{idx}] prim_katsayisi geçersiz: {katsayi_raw!r}")

        il_key = normalize_il_anahtari(str(raw.get("il_anahtari") or raw.get("il") or ""))
        ilce_key = normalize_il_anahtari(str(raw.get("ilce_anahtari") or raw.get("ilce") or ""))
        cat = TR61_DISTRICTS_BY_KEY.get((il_key, ilce_key))

        il_ad = str(raw.get("il") or (cat["il"] if cat else il_key)).strip()
        ilce_ad = str(raw.get("ilce") or (cat["ilce"] if cat else ilce_key)).strip()
        if not ilce_ad:
            raise ValueError(f"ilce_verileri[{idx}] ilçe adı eksik.")

        enlem = raw.get("enlem")
        boylam = raw.get("boylam")
        if (enlem is None or boylam is None) and cat is not None:
            enlem = cat["enlem"]
            boylam = cat["boylam"]

        lat_val = float(enlem) if enlem is not None and not isinstance(enlem, bool) else None
        lon_val = float(boylam) if boylam is not None and not isinstance(boylam, bool) else None
        if lat_val is not None and not math.isfinite(lat_val):
            lat_val = None
        if lon_val is not None and not math.isfinite(lon_val):
            lon_val = None

        risk_raw = raw.get("risk_skoru")
        risk_val = (
            float(risk_raw)
            if isinstance(risk_raw, (int, float)) and not isinstance(risk_raw, bool) and math.isfinite(float(risk_raw))
            else None
        )

        kategori = classify_coefficient(katsayi)
        rows.append({
            "il": il_ad,
            "il_anahtari": il_key,
            "ilce": ilce_ad,
            "ilce_anahtari": ilce_key,
            "etiket": f"{ilce_ad} ({il_ad})",
            "prim_katsayisi": round(katsayi, 4),
            "risk_skoru": risk_val,
            "kategori": kategori,
            "enlem": lat_val,
            "boylam": lon_val,
        })

    if not rows:
        raise ValueError("Grafik üretmek için en az 1 ilçe kaydı gereklidir.")
    return rows


def _figure_to_svg(fig: Figure, rc_overrides: dict[str, Any]) -> str:
    buf = io.StringIO()
    with rc_context(rc_overrides):
        canvas = FigureCanvasSVG(fig)
        canvas.print_svg(buf)
    svg_text = buf.getvalue()
    # XML bildirimi HTML5 içine doğrudan gömülürken sorun çıkarmaması için baştaki <?xml ...?> ve DOCTYPE'ı sadeleştir
    svg_start = svg_text.find("<svg")
    if svg_start != -1:
        svg_text = svg_text[svg_start:]
    return svg_text.strip()


def _base_rc(palet: dict[str, Any]) -> dict[str, Any]:
    return {
        "font.family": "sans-serif",
        "font.sans-serif": list(palet["yazi_tipi"]),
        "svg.fonttype": "none",
        "axes.edgecolor": palet["sinir"],
        "axes.linewidth": 0.8,
        "text.color": palet["metin"],
        "axes.labelcolor": palet["ikincil_metin"],
        "xtick.color": palet["ikincil_metin"],
        "ytick.color": palet["metin"],
    }


def _baslik_yaz(fig: Figure, baslik: str, alt_baslik: str, p: Mapping[str, Any]) -> None:
    """Başlık ve alt başlığı üst kenardan sabit uzaklığa yazar (grafik yüksekliğinden bağımsız)."""
    h = fig.get_figheight()
    fig.text(0.02, 1.0 - 0.08 / h, baslik, fontsize=11.5, fontweight="bold", color=p["ana"], va="top")
    fig.text(0.02, 1.0 - 0.32 / h, alt_baslik, fontsize=8.4, color=p["ikincil_metin"], va="top")


def _metin_genislikleri(metinler: Sequence[str], punto: float, *, kalin: bool) -> list[float]:
    """Metinlerin kullanılan yazı tipindeki gerçek genişliği (punto). Etkin rc yazı tipini kullanır."""
    from matplotlib.font_manager import FontProperties
    from matplotlib.textpath import TextPath

    fp = FontProperties(weight="semibold" if kalin else "normal")
    return [TextPath((0, 0), m, size=punto, prop=fp).get_extents().width for m in metinler]


def _harita_olculeri(fig_w: float = GRAFIK_GENISLIK_INC) -> dict[str, float]:
    """Harita yüksekliği (inç), eksen sınırları ve etiket yerleşimindeki punto/derece oranları."""
    lons = [d["boylam"] for d in TR61_DISTRICT_CATALOG]
    lats = [d["enlem"] for d in TR61_DISTRICT_CATALOG]
    x_min, x_max = min(lons) - 0.60, max(lons) + 0.60
    y_min, y_max = min(lats) - 0.28, max(lats) + 0.28
    aspect = 1.0 / math.cos(math.radians(sum(lats) / len(lats)))
    sol, sag, ust, alt = 0.62, 0.10, 0.82, 0.50  # inç
    kutu_w = fig_w - sol - sag
    oran = (x_max - x_min) / ((y_max - y_min) * aspect)
    kutu_h = kutu_w / oran
    fig_h = ust + alt + kutu_h
    return {
        "fig_h": fig_h,
        "x_min": x_min, "x_max": x_max, "y_min": y_min, "y_max": y_max, "aspect": aspect,
        "sol": sol / fig_w, "alt": alt / fig_h, "w": kutu_w / fig_w, "h": kutu_h / fig_h,
        "pt_per_lon": kutu_w * 72.0 / (x_max - x_min),
        "pt_per_lat": kutu_h * 72.0 / (y_max - y_min),
    }


def katsayi_cubuk_grafigi_svg(
    ilce_verileri: Sequence[Mapping[str, Any]],
    *,
    palet: Mapping[str, Any] | None = None,
    baslik: str | None = None,
    alt_baslik: str | None = None,
) -> str:
    """
    İlçeleri katsayıya göre sıralayan, 1,00 ortalamasını referans alan ve
    1'in altı / üstü için ayrı kurumsal renk kullanan SVG yatay çubuk grafik üretir.
    """
    p = merge_palette(palet)
    rows = normalize_chart_rows(ilce_verileri)
    # En yüksek katsayı üstte, en düşük altta
    ordered = sorted(
        rows,
        key=lambda r: (r["prim_katsayisi"], r["risk_skoru"] if r["risk_skoru"] is not None else 0.0, r["etiket"]),
        reverse=True,
    )

    n = len(ordered)
    count_alt = sum(1 for r in ordered if r["kategori"] == "alt")
    count_orta = sum(1 for r in ordered if r["kategori"] == "orta")
    count_ust = sum(1 for r in ordered if r["kategori"] == "ust")

    # Başlık alanı sabit yüksekliktedir; ilçe sayısı azalınca yazılar birbirine yaklaşmaz.
    ust_in, alt_in = 1.02, 0.52
    fig_width = GRAFIK_GENISLIK_INC
    fig_height = min(AZAMI_YUKSEKLIK_INC, ust_in + alt_in + max(0.85, (0.21 if n > 6 else 0.34) * n))
    punto = 8.0 if n > 25 else 8.8
    rc = _base_rc(p)

    with rc_context(rc):
        fig = Figure(figsize=(fig_width, fig_height), dpi=150, facecolor=p["arka_plan"])
        ax = fig.add_axes([0.28, alt_in / fig_height, 0.69, 1.0 - (ust_in + alt_in) / fig_height])
        ax.set_facecolor(p["arka_plan"])

        y_positions = list(range(n))
        vals = [r["prim_katsayisi"] for r in ordered]
        colors = [p[r["kategori"]] for r in ordered]
        labels = [r["etiket"] for r in ordered]

        min_v = min(min(vals), 1.0)
        max_v = max(max(vals), 1.0)
        span = max(max_v - min_v, 0.20)
        x_lo = max(0.0, min_v - span * 0.28)
        x_hi = max_v + span * 0.28

        bar_h = 0.42 if n == 1 else (0.58 if n <= 6 else 0.68)

        # Arka plan şeritleri (okunabilirlik için)
        for y in y_positions:
            if y % 2 == 1:
                ax.axhspan(y - 0.5, y + 0.5, color=p["yuzey"], zorder=0)

        ax.grid(axis="x", color=p["izgara"], linestyle="-", linewidth=0.7, zorder=1)
        ax.axvline(1.0, color=p["ana"], linestyle="--", linewidth=1.25, zorder=3)

        # 1,00 referansından sapmalı çubuklar
        for y, v, col, r in zip(y_positions, vals, colors, ordered):
            delta = v - 1.0
            if abs(delta) < 0.005:
                # Tam 1,00 olan ilçeleri net bir orta belirteçle göster
                ax.scatter([1.0], [y], s=52, color=col, edgecolors=p["arka_plan"], linewidths=0.9, zorder=4)
            else:
                left = 1.0 if delta > 0 else v
                width = abs(delta)
                ax.barh(y, width, left=left, height=bar_h, color=col, edgecolor="none", alpha=0.92, zorder=3)

            text_str = f"{_tr_num(v, 2)} ({_tr_pct_delta(v)})"
            pad = span * 0.022
            if delta < -0.005:
                ax.text(
                    v - pad,
                    y,
                    text_str,
                    va="center",
                    ha="right",
                    fontsize=punto,
                    fontweight="semibold",
                    color=p["metin"],
                    zorder=5,
                )
            else:
                ax.text(
                    max(v, 1.0) + pad,
                    y,
                    text_str,
                    va="center",
                    ha="left",
                    fontsize=punto,
                    fontweight="semibold",
                    color=p["metin"],
                    zorder=5,
                )

        ax.set_yticks(y_positions)
        ax.set_yticklabels(labels, fontsize=punto, color=p["metin"])
        ax.invert_yaxis()
        ax.set_xlim(x_lo, x_hi)
        if n == 1:
            ax.set_ylim(0.85, -0.85)
        else:
            ax.set_ylim(n - 0.4, -0.6)

        ax.xaxis.set_major_formatter(lambda x, _pos: _tr_num(x, 2))
        ax.tick_params(axis="x", labelsize=8.4)
        ax.tick_params(axis="y", length=0, pad=6)
        ax.set_xlabel("Göreli Prim Katsayısı (1,00 = 43 İlçe Ortalaması)", fontsize=8.8, labelpad=5)

        for spine in ("top", "right"):
            ax.spines[spine].set_visible(False)
        ax.spines["left"].set_color(p["sinir"])
        ax.spines["bottom"].set_color(p["sinir"])

        # Başlık, alt başlık ve gösterge (lejant)
        title_text = baslik or (
            f"TR61 İlçeleri Göreli Katsayı Sıralaması ({n} İlçe)"
            if n > 1
            else f"Seçili İlçe Göreli Katsayısı — {ordered[0]['etiket']}"
        )
        subtitle_text = alt_baslik or (
            "Katsayı = İlçe Risk Puanı ÷ 43 İlçe Ortalama Riski  ·  "
            f"1,00 altı: {count_alt}  ·  Ortalama: {count_orta}  ·  1,00 üstü: {count_ust}"
        )
        _baslik_yaz(fig, title_text, subtitle_text, p)

        legend_handles = [
            Patch(facecolor=p["ust"], label=f"Ortalamanın üstü (> 1,00): {count_ust}"),
            Patch(facecolor=p["orta"], label=f"Ortalama (= 1,00): {count_orta}"),
            Patch(facecolor=p["alt"], label=f"Ortalamanın altı (< 1,00): {count_alt}"),
            Line2D([0], [0], color=p["ana"], linestyle="--", linewidth=1.2, label="TR61 Ortalaması (1,00)"),
        ]
        fig.legend(
            handles=legend_handles,
            loc="upper left",
            bbox_to_anchor=(0.01, 1.0 - 0.50 / fig_height),
            ncol=2,
            frameon=False,
            fontsize=8.4,
            handlelength=1.4,
            columnspacing=1.2,
        )

    return _figure_to_svg(fig, rc)


def _label_box(
    lx: float,
    ly: float,
    w_deg: float,
    h_deg: float,
    ha: str,
) -> tuple[float, float, float, float]:
    """Verilen hizalama ve boyutlara göre (x0, y0, x1, y1) veri kutusu döndürür."""
    half_h = h_deg * 0.5
    if ha == "left":
        return (lx, ly - half_h, lx + w_deg, ly + half_h)
    if ha == "right":
        return (lx - w_deg, ly - half_h, lx, ly + half_h)
    half_w = w_deg * 0.5
    return (lx - half_w, ly - half_h, lx + half_w, ly + half_h)


def _rect_overlap_area(
    a: tuple[float, float, float, float],
    b: tuple[float, float, float, float],
) -> float:
    ox = min(a[2], b[2]) - max(a[0], b[0])
    if ox <= 0.0:
        return 0.0
    oy = min(a[3], b[3]) - max(a[1], b[1])
    if oy <= 0.0:
        return 0.0
    return ox * oy


def _segments_intersect(
    p1: tuple[float, float],
    p2: tuple[float, float],
    q1: tuple[float, float],
    q2: tuple[float, float],
) -> bool:
    """İki doğru parçasının (uç noktalar hariç) kesişip kesişmediğini denetler."""
    def _orient(a: tuple[float, float], b: tuple[float, float], c: tuple[float, float]) -> float:
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    o1 = _orient(p1, p2, q1)
    o2 = _orient(p1, p2, q2)
    o3 = _orient(q1, q2, p1)
    o4 = _orient(q1, q2, p2)
    return (o1 * o2 < 0.0) and (o3 * o4 < 0.0)


def _district_map_label(row: Mapping[str, Any]) -> str:
    kisa_ad = f"{row['il']} Merkez" if row["ilce_anahtari"] == "MERKEZ" else row["ilce"]
    return f"{kisa_ad} ({_tr_num(float(row['prim_katsayisi']), 2)})"


def _place_non_overlapping_labels(
    points: list[dict[str, Any]],
    x_span: float,
    y_span: float,
    *,
    labels: Sequence[str] | None = None,
    bounds: tuple[float, float, float, float] | None = None,
    font_sz: float = 6.2,
    pt_per_lon: float = 87.5,
    pt_per_lat: float = 110.1,
    genislikler_pt: Sequence[float] | None = None,
) -> list[tuple[float, float, str]]:
    """
    Haritada yakın komşu ilçelerin etiketlerinin üst üste binmemesi, noktalara
    basmaması ve eksen dışına taşmaması için gerçek metin kutusu boyutlarına
    (`ha` = left/right/center) dayalı deterministik yerleşim hesaplar.
    """
    n = len(points)
    if n == 0:
        return []

    label_texts = list(labels) if labels is not None else [_district_map_label(pt) for pt in points]
    if bounds is None:
        xs = [pt["boylam"] for pt in points]
        ys = [pt["enlem"] for pt in points]
        x_min, x_max = min(xs) - x_span * 0.2, max(xs) + x_span * 0.2
        y_min, y_max = min(ys) - y_span * 0.2, max(ys) + y_span * 0.2
    else:
        x_min, x_max, y_min, y_max = bounds

    # Ölçülen genişlik verilmişse o, yoksa güvenli karakter genişliği kullanılır (derece)
    if genislikler_pt is None:
        genislikler_pt = [len(txt) * 0.64 * font_sz + 0.65 * font_sz for txt in label_texts]
    widths = [(w + 0.3 * font_sz) / pt_per_lon for w in genislikler_pt]
    h_deg = (1.3 * font_sz) / pt_per_lat

    # Her noktanın çevrelediği daire kutusu (etiketlerin başka noktaların üzerine binmemesi için)
    dot_rx = 9.6 / pt_per_lon
    dot_ry = 9.6 / pt_per_lat
    dot_boxes = [
        (pt["boylam"] - dot_rx, pt["enlem"] - dot_ry, pt["boylam"] + dot_rx, pt["enlem"] + dot_ry)
        for pt in points
    ]

    if n == 1:
        pt = points[0]
        lx = pt["boylam"] + dot_rx * 1.45
        ly = pt["enlem"] + dot_ry * 0.9
        ha = "left"
        if lx + widths[0] > x_max - 0.04:
            lx = pt["boylam"] - dot_rx * 1.45
            ha = "right"
        return [(lx, ly, ha)]

    # Yoğun kümelerdeki ilçeleri önce yerleştir (deterministik sıralama)
    neighbor_counts = [
        sum(
            1
            for j, other in enumerate(points)
            if i != j and math.hypot(pt["boylam"] - other["boylam"], (pt["enlem"] - other["enlem"]) * 1.25) < 0.45
        )
        for i, pt in enumerate(points)
    ]
    order = sorted(
        range(n),
        key=lambda i: (-neighbor_counts[i], points[i]["il_anahtari"], points[i]["ilce_anahtari"]),
    )

    # Aday yönler ve uzaklık halkaları (önce yakın, sonra orta ve geniş)
    directions: list[tuple[float, float, str]] = [
        (1.0, 0.25, "left"),
        (-1.0, 0.25, "right"),
        (1.0, -0.25, "left"),
        (-1.0, -0.25, "right"),
        (0.75, 0.70, "left"),
        (-0.75, 0.70, "right"),
        (0.75, -0.70, "left"),
        (-0.75, -0.70, "right"),
        (0.0, 1.0, "center"),
        (0.0, -1.0, "center"),
        (0.38, 0.95, "left"),
        (-0.38, 0.95, "right"),
        (0.38, -0.95, "left"),
        (-0.38, -0.95, "right"),
        (1.0, 0.0, "left"),
        (-1.0, 0.0, "right"),
    ]
    radii_pt = (9.5, 14.5, 20.5, 28.0, 37.0, 48.0, 60.0, 74.0)

    pad_x = 0.045
    pad_y = 0.035

    def _candidates_for(idx: int) -> list[tuple[float, float, str, float]]:
        px = points[idx]["boylam"]
        py = points[idx]["enlem"]
        cands: list[tuple[float, float, str, float]] = []
        for r_pt in radii_pt:
            rx = r_pt / pt_per_lon
            ry = r_pt / pt_per_lat
            for ux, uy, ha in directions:
                lx = px + ux * rx
                ly = py + uy * ry
                cands.append((lx, ly, ha, r_pt))
        return cands

    placed: list[tuple[float, float, str] | None] = [None] * n
    placed_boxes: list[tuple[float, float, float, float] | None] = [None] * n

    def _score_candidate(idx: int, lx: float, ly: float, ha: str, r_pt: float) -> float:
        box = _label_box(lx, ly, widths[idx], h_deg, ha)
        score = r_pt * 0.35

        # Eksen sınırları dışına taşma cezası
        out_x = max(0.0, (x_min + pad_x) - box[0]) + max(0.0, box[2] - (x_max - pad_x))
        out_y = max(0.0, (y_min + pad_y) - box[1]) + max(0.0, box[3] - (y_max - pad_y))
        if out_x > 0.0 or out_y > 0.0:
            score += 50000.0 + (out_x + out_y) * 50000.0

        # Diğer etiket kutularıyla çakışma cezası
        for j, other_box in enumerate(placed_boxes):
            if j == idx or other_box is None:
                continue
            ov = _rect_overlap_area(box, other_box)
            if ov > 0.0:
                score += 20000.0 + ov * 400000.0

        # İlçe noktalarının üzerine binme cezası
        for j, dbox in enumerate(dot_boxes):
            ov = _rect_overlap_area(box, dbox)
            if ov > 0.0:
                score += (3500.0 if j == idx else 2200.0) + ov * 40000.0

        # Kılavuz çizgilerinin kesişme veya başka noktanın üzerinden geçme cezası
        p_self = (points[idx]["boylam"], points[idx]["enlem"])
        l_self = (lx, ly)
        seg_dx = (l_self[0] - p_self[0]) * pt_per_lon
        seg_dy = (l_self[1] - p_self[1]) * pt_per_lat
        seg_len2 = seg_dx * seg_dx + seg_dy * seg_dy
        if seg_len2 > 1e-6:
            for j, other_pt in enumerate(points):
                if j == idx:
                    continue
                ox = (other_pt["boylam"] - p_self[0]) * pt_per_lon
                oy = (other_pt["enlem"] - p_self[1]) * pt_per_lat
                t = max(0.0, min(1.0, (ox * seg_dx + oy * seg_dy) / seg_len2))
                dist_pt = math.hypot(ox - t * seg_dx, oy - t * seg_dy)
                if dist_pt < 9.0:
                    score += 450.0
        for j, pl in enumerate(placed):
            if j == idx or pl is None:
                continue
            p_other = (points[j]["boylam"], points[j]["enlem"])
            l_other = (pl[0], pl[1])
            if _segments_intersect(p_self, l_self, p_other, l_other):
                score += 180.0

        # Eksen merkezinden dışa doğru hafif tercih (kümeyi açar)
        if ha == "center":
            score += 2.0

        return score

    # 1. Aşama: Yoğunluk sırasıyla en düşük maliyetli aday seçimi
    for idx in order:
        best_cand = min(
            _candidates_for(idx),
            key=lambda c: _score_candidate(idx, c[0], c[1], c[2], c[3]),
        )
        placed[idx] = (best_cand[0], best_cand[1], best_cand[2])
        placed_boxes[idx] = _label_box(best_cand[0], best_cand[1], widths[idx], h_deg, best_cand[2])

    # 2. Aşama: 2 tur koordinat iyileştirme (daha yakın ve çakışmasız konum varsa düzelt)
    for _ in range(2):
        changed = False
        for idx in order:
            cur = placed[idx]
            assert cur is not None
            best_cand = min(
                _candidates_for(idx),
                key=lambda c: _score_candidate(idx, c[0], c[1], c[2], c[3]),
            )
            new_val = (best_cand[0], best_cand[1], best_cand[2])
            if new_val != cur:
                placed[idx] = new_val
                placed_boxes[idx] = _label_box(new_val[0], new_val[1], widths[idx], h_deg, new_val[2])
                changed = True
        if not changed:
            break

    return [p for p in placed if p is not None]


def tr61_ilce_haritasi_svg(
    ilce_verileri: Sequence[Mapping[str, Any]],
    *,
    palet: Mapping[str, Any] | None = None,
    baslik: str | None = None,
    alt_baslik: str | None = None,
) -> str:
    """
    TR61 ilçelerinin WGS84 koordinatlarından renkli nokta haritası (SVG) üretir.
    1,00 altı ve üstü ayrı renkte gösterilir; alt kapsamda tüm TR61 bağlamı soluk
    referans noktalarıyla korunur.
    """
    p = merge_palette(palet)
    rows = normalize_chart_rows(ilce_verileri)
    geo_rows = [r for r in rows if r["enlem"] is not None and r["boylam"] is not None]
    if not geo_rows:
        raise ValueError("Harita üretmek için geçerli enlem/boylam içeren en az 1 ilçe gereklidir.")

    active_keys = {(r["il_anahtari"], r["ilce_anahtari"]) for r in geo_rows}
    is_subset = len(active_keys) < len(TR61_DISTRICT_CATALOG)

    olcu = _harita_olculeri()
    fig_w, fig_h = GRAFIK_GENISLIK_INC, olcu["fig_h"]
    x_min, x_max, y_min, y_max = (olcu[k] for k in ("x_min", "x_max", "y_min", "y_max"))
    pt_per_lon, pt_per_lat = olcu["pt_per_lon"], olcu["pt_per_lat"]

    count_alt = sum(1 for r in geo_rows if r["kategori"] == "alt")
    count_orta = sum(1 for r in geo_rows if r["kategori"] == "orta")
    count_ust = sum(1 for r in geo_rows if r["kategori"] == "ust")

    rc = _base_rc(p)
    with rc_context(rc):
        fig = Figure(figsize=(fig_w, fig_h), dpi=150, facecolor=p["arka_plan"])
        ax = fig.add_axes([olcu["sol"], olcu["alt"], olcu["w"], olcu["h"]])
        ax.set_facecolor(p["yuzey"])
        ax.set_aspect(olcu["aspect"])
        ax.grid(True, color=p["izgara"], linestyle=":", linewidth=0.8, zorder=1)

        # Arka plan il isimleri
        for il_ad, (lx, ly) in _PROVINCE_LABEL_POS.items():
            ax.text(
                lx,
                ly,
                il_ad,
                fontsize=12.5,
                fontweight="bold",
                color=p["sinir"],
                alpha=0.65,
                ha="center",
                va="center",
                zorder=1,
            )

        # Alt kapsam seçiliyse diğer TR61 ilçelerini soluk bağlam noktası olarak çiz
        if is_subset:
            bg_lons = [
                d["boylam"]
                for d in TR61_DISTRICT_CATALOG
                if (d["il_anahtari"], d["ilce_anahtari"]) not in active_keys
            ]
            bg_lats = [
                d["enlem"]
                for d in TR61_DISTRICT_CATALOG
                if (d["il_anahtari"], d["ilce_anahtari"]) not in active_keys
            ]
            if bg_lons:
                ax.scatter(
                    bg_lons,
                    bg_lats,
                    s=28,
                    facecolor=p["arka_plan"],
                    edgecolors=p["sinir"],
                    linewidths=0.9,
                    zorder=2,
                )

        # Aktif ilçeleri katsayı rengine göre çiz
        for r in geo_rows:
            k = r["prim_katsayisi"]
            col = p[r["kategori"]]
            size = 110 if len(geo_rows) == 1 else (75 + min(130, abs(k - 1.0) * 320))
            ax.scatter(
                [r["boylam"]],
                [r["enlem"]],
                s=size,
                facecolor=col,
                edgecolors=p["arka_plan"],
                linewidths=1.2,
                alpha=0.94,
                zorder=4,
            )

        # Çakışmasız ilçe etiketleri (gerçek metin kutusu boyutlarına göre)
        font_sz = 9.5 if len(geo_rows) <= 5 else (8.8 if len(geo_rows) <= 15 else HARITA_PUNTO)
        kalin = len(geo_rows) <= 12
        etiketler = [_district_map_label(r) for r in geo_rows]
        label_positions = _place_non_overlapping_labels(
            geo_rows,
            x_max - x_min,
            y_max - y_min,
            labels=etiketler,
            bounds=(x_min, x_max, y_min, y_max),
            font_sz=font_sz,
            pt_per_lon=pt_per_lon,
            pt_per_lat=pt_per_lat,
            genislikler_pt=_metin_genislikleri(etiketler, font_sz, kalin=kalin),
        )
        for r, etiket_metni, (lx, ly, ha) in zip(geo_rows, etiketler, label_positions):
            dist_pt = math.hypot((lx - r["boylam"]) * pt_per_lon, (ly - r["enlem"]) * pt_per_lat)
            if dist_pt > 10.5:
                ax.plot(
                    [r["boylam"], lx],
                    [r["enlem"], ly],
                    color=p["sinir"],
                    linewidth=0.65,
                    zorder=3,
                )
            ax.text(
                lx,
                ly,
                etiket_metni,
                fontsize=font_sz,
                fontweight="semibold" if kalin else "normal",
                color=p["metin"],
                ha=ha,
                va="center",
                bbox={"boxstyle": "round,pad=0.14", "facecolor": p["arka_plan"], "edgecolor": "none", "alpha": 0.82},
                zorder=5,
            )

        ax.set_xlim(x_min, x_max)
        ax.set_ylim(y_min, y_max)
        ax.xaxis.set_major_formatter(lambda x, _pos: f"{_tr_num(x, 1)}°D")
        ax.yaxis.set_major_formatter(lambda y, _pos: f"{_tr_num(y, 1)}°K")
        ax.tick_params(labelsize=8.4)
        ax.set_xlabel("Boylam (WGS84)", fontsize=8.6, labelpad=4)
        ax.set_ylabel("Enlem (WGS84)", fontsize=8.6, labelpad=4)

        for spine in ax.spines.values():
            spine.set_color(p["sinir"])

        title_text = baslik or (
            f"TR61 Bölgesi İlçe Katsayı Haritası ({len(geo_rows)} İlçe)"
            if not is_subset
            else f"TR61 Seçili Kapsam Haritası ({len(geo_rows)} / {len(TR61_DISTRICT_CATALOG)} İlçe)"
        )
        subtitle_text = alt_baslik or (
            "Nokta rengi 1,00 referansına göre göreli katsayı yönünü, boyutu ortalamadan sapmayı gösterir."
        )
        _baslik_yaz(fig, title_text, subtitle_text, p)

        legend_items = [
            Line2D([0], [0], marker="o", color="none", markerfacecolor=p["ust"], markeredgecolor=p["arka_plan"], markersize=7.5, label=f"1,00 üstü ({count_ust})"),
            Line2D([0], [0], marker="o", color="none", markerfacecolor=p["orta"], markeredgecolor=p["arka_plan"], markersize=7.5, label=f"Ortalama = 1,00 ({count_orta})"),
            Line2D([0], [0], marker="o", color="none", markerfacecolor=p["alt"], markeredgecolor=p["arka_plan"], markersize=7.5, label=f"1,00 altı ({count_alt})"),
        ]
        if is_subset:
            legend_items.append(
                Line2D([0], [0], marker="o", color="none", markerfacecolor=p["arka_plan"], markeredgecolor=p["sinir"], markersize=6.5, label="Kapsam dışı TR61 ilçesi")
            )
        fig.legend(
            handles=legend_items,
            loc="upper left",
            bbox_to_anchor=(0.01, 1.0 - 0.48 / fig_h),
            ncol=len(legend_items),
            frameon=False,
            fontsize=8.4,
            handletextpad=0.4,
            columnspacing=1.0,
        )

    return _figure_to_svg(fig, rc)


def grafikleri_hazirla(
    ilce_verileri: Sequence[Mapping[str, Any]],
    *,
    cikti_dizini: Path | str | None = None,
    palet: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Çubuk grafik ve ilçe haritasını SVG olarak üretir; `cikti_dizini` verilirse
    `katsayi_cubuk.svg` ve `tr61_harita.svg` dosyalarını BOM'suz UTF-8 kaydeder.
    """
    rows = normalize_chart_rows(ilce_verileri)
    cubuk_svg = katsayi_cubuk_grafigi_svg(rows, palet=palet)
    harita_svg = tr61_ilce_haritasi_svg(rows, palet=palet)

    en_dusuk = min(rows, key=lambda r: r["prim_katsayisi"])
    en_yuksek = max(rows, key=lambda r: r["prim_katsayisi"])
    ozet = {
        "toplam": len(rows),
        "alt": sum(1 for r in rows if r["kategori"] == "alt"),
        "orta": sum(1 for r in rows if r["kategori"] == "orta"),
        "ust": sum(1 for r in rows if r["kategori"] == "ust"),
        "en_dusuk": {"il": en_dusuk["il"], "ilce": en_dusuk["ilce"], "prim_katsayisi": en_dusuk["prim_katsayisi"]},
        "en_yuksek": {"il": en_yuksek["il"], "ilce": en_yuksek["ilce"], "prim_katsayisi": en_yuksek["prim_katsayisi"]},
    }

    dosyalar: dict[str, str] = {}
    if cikti_dizini is not None:
        out_dir = Path(cikti_dizini)
        out_dir.mkdir(parents=True, exist_ok=True)
        cubuk_path = out_dir / "katsayi_cubuk.svg"
        harita_path = out_dir / "tr61_harita.svg"
        cubuk_path.write_text(cubuk_svg + "\n", encoding="utf-8")
        harita_path.write_text(harita_svg + "\n", encoding="utf-8")
        dosyalar = {"cubuk_svg_yolu": str(cubuk_path), "harita_svg_yolu": str(harita_path)}

    return {
        "cubuk_svg": cubuk_svg,
        "harita_svg": harita_svg,
        "ozet": ozet,
        **dosyalar,
    }


def _extract_rows_from_json(path: Path) -> list[dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        bolge = (data.get("payload") or {}).get("output", {}).get("bolge_riskleri")
        if isinstance(bolge, list):
            return bolge
        if isinstance(data.get("bolge_riskleri"), list):
            return data["bolge_riskleri"]
    raise ValueError(f"Desteklenen ilçe listesi bulunamadı: {path}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="EMİN SİGORTA — TR61 SVG Rapor Grafikleri (#113)")
    parser.add_argument("--input", type=Path, required=True, help="Ajan 2 JSON çıktı dosyası")
    parser.add_argument("--out-dir", type=Path, required=True, help="SVG çıktılarının yazılacağı klasör")
    args = parser.parse_args(argv)

    rows = _extract_rows_from_json(args.input)
    sonuc = grafikleri_hazirla(rows, cikti_dizini=args.out_dir)
    print(
        f"[OK] SVG grafikler üretildi ({sonuc['ozet']['toplam']} ilçe): "
        f"{sonuc['cubuk_svg_yolu']} · {sonuc['harita_svg_yolu']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
