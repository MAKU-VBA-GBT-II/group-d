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

_PROVINCE_LABEL_POS: dict[str, tuple[float, float]] = {
    "ANTALYA": (31.38, 36.42),
    "BURDUR": (29.78, 37.65),
    "ISPARTA": (31.18, 38.30),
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

    fig_width = 7.4
    fig_height = max(3.2, min(11.4, 1.85 + 0.215 * n))
    rc = _base_rc(p)

    with rc_context(rc):
        fig = Figure(figsize=(fig_width, fig_height), dpi=150, facecolor=p["arka_plan"])
        top_margin = 0.78 if n <= 6 else (0.855 if n <= 20 else 0.885)
        bottom_margin = 0.16 if n <= 6 else 0.065
        ax = fig.add_axes([0.28, bottom_margin, 0.67, top_margin - bottom_margin])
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
                    fontsize=7.6 if n > 25 else 8.6,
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
                    fontsize=7.6 if n > 25 else 8.6,
                    fontweight="semibold",
                    color=p["metin"],
                    zorder=5,
                )

        ax.set_yticks(y_positions)
        ax.set_yticklabels(labels, fontsize=7.6 if n > 25 else 8.8, color=p["metin"])
        ax.invert_yaxis()
        ax.set_xlim(x_lo, x_hi)
        if n == 1:
            ax.set_ylim(0.85, -0.85)
        else:
            ax.set_ylim(n - 0.4, -0.6)

        ax.xaxis.set_major_formatter(lambda x, _pos: _tr_num(x, 2))
        ax.tick_params(axis="x", labelsize=8.2)
        ax.tick_params(axis="y", length=0, pad=6)
        ax.set_xlabel("Göreli Prim Katsayısı (1,00 = 43 İlçe Ortalaması)", fontsize=8.5, labelpad=6)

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
        fig.text(0.03, 0.980, title_text, fontsize=11.5, fontweight="bold", color=p["ana"], va="top")
        fig.text(0.03, 0.952 if n > 20 else (0.930 if n > 6 else 0.905), subtitle_text, fontsize=8.2, color=p["ikincil_metin"], va="top")

        legend_handles = [
            Patch(facecolor=p["ust"], label=f"Ortalamanın üstü (> 1,00): {count_ust}"),
            Patch(facecolor=p["orta"], label=f"Ortalama (= 1,00): {count_orta}"),
            Patch(facecolor=p["alt"], label=f"Ortalamanın altı (< 1,00): {count_alt}"),
            Line2D([0], [0], color=p["ana"], linestyle="--", linewidth=1.2, label="TR61 Ortalaması (1,00)"),
        ]
        ax.legend(
            handles=legend_handles,
            loc="lower left",
            bbox_to_anchor=(-0.34, 1.005),
            ncol=2,
            frameon=False,
            fontsize=7.6,
            handlelength=1.4,
            columnspacing=1.2,
        )

    return _figure_to_svg(fig, rc)


def _place_non_overlapping_labels(
    points: list[dict[str, Any]],
    x_span: float,
    y_span: float,
) -> list[tuple[float, float]]:
    """
    Haritada yakın komşu ilçelerin etiketlerinin üst üste binmemesi için
    deterministik itme (repulsion) yerleştirmesi hesaplar.
    """
    # Başlangıç konumları: noktanın hemen kuzeydoğusu
    dx_base = x_span * 0.018
    dy_base = y_span * 0.024
    positions: list[list[float]] = [
        [pt["boylam"] + dx_base, pt["enlem"] + dy_base] for pt in points
    ]
    if len(points) <= 1:
        return [(p[0], p[1]) for p in positions]

    min_dx = x_span * 0.088
    min_dy = y_span * 0.044

    for _ in range(45):
        moved = False
        for i in range(len(points)):
            for j in range(i + 1, len(points)):
                dx = positions[i][0] - positions[j][0]
                dy = positions[i][1] - positions[j][1]
                if abs(dx) < min_dx and abs(dy) < min_dy:
                    overlap_y = (min_dy - abs(dy)) * 0.52
                    overlap_x = (min_dx - abs(dx)) * 0.25
                    sign_y = 1.0 if dy >= 0 else -1.0
                    sign_x = 1.0 if dx >= 0 else -1.0
                    if abs(dy) < 1e-6:
                        sign_y = 1.0 if points[i]["enlem"] >= points[j]["enlem"] else -1.0
                    positions[i][1] += sign_y * overlap_y
                    positions[j][1] -= sign_y * overlap_y
                    positions[i][0] += sign_x * overlap_x
                    positions[j][0] -= sign_x * overlap_x
                    moved = True
        if not moved:
            break

    # Noktadan aşırı uzaklaşmayı sınırla
    max_x_off = x_span * 0.14
    max_y_off = y_span * 0.11
    clamped: list[tuple[float, float]] = []
    for pt, pos in zip(points, positions):
        nx = max(pt["boylam"] - max_x_off, min(pt["boylam"] + max_x_off, pos[0]))
        ny = max(pt["enlem"] - max_y_off, min(pt["enlem"] + max_y_off, pos[1]))
        clamped.append((nx, ny))
    return clamped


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

    all_lons = [d["boylam"] for d in TR61_DISTRICT_CATALOG]
    all_lats = [d["enlem"] for d in TR61_DISTRICT_CATALOG]
    x_min = min(all_lons) - 0.38
    x_max = max(all_lons) + 0.42
    y_min = min(all_lats) - 0.28
    y_max = max(all_lats) + 0.30
    x_span = x_max - x_min
    y_span = y_max - y_min
    mean_lat = sum(all_lats) / len(all_lats)

    count_alt = sum(1 for r in geo_rows if r["kategori"] == "alt")
    count_orta = sum(1 for r in geo_rows if r["kategori"] == "orta")
    count_ust = sum(1 for r in geo_rows if r["kategori"] == "ust")

    rc = _base_rc(p)
    with rc_context(rc):
        fig = Figure(figsize=(7.4, 5.4), dpi=150, facecolor=p["arka_plan"])
        ax = fig.add_axes([0.09, 0.11, 0.87, 0.72])
        ax.set_facecolor(p["yuzey"])
        ax.set_aspect(1.0 / math.cos(math.radians(mean_lat)))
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

        # Çakışmasız ilçe etiketleri
        label_positions = _place_non_overlapping_labels(geo_rows, x_span, y_span)
        font_sz = 9.0 if len(geo_rows) <= 5 else (7.6 if len(geo_rows) <= 15 else 6.4)
        for r, (lx, ly) in zip(geo_rows, label_positions):
            # Merkezlere il ön eki ekle ki Burdur Merkez / Isparta Merkez karışmasın
            kisa_ad = f"{r['il']} Merkez" if r["ilce_anahtari"] == "MERKEZ" else r["ilce"]
            etiket_metni = f"{kisa_ad} ({_tr_num(r['prim_katsayisi'], 2)})"
            dist = math.hypot(lx - r["boylam"], ly - r["enlem"])
            if dist > 0.06:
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
                fontweight="semibold" if len(geo_rows) <= 12 else "normal",
                color=p["metin"],
                ha="left" if lx >= r["boylam"] else "right",
                va="center",
                bbox={"boxstyle": "round,pad=0.14", "facecolor": p["arka_plan"], "edgecolor": "none", "alpha": 0.78},
                zorder=5,
            )

        ax.set_xlim(x_min, x_max)
        ax.set_ylim(y_min, y_max)
        ax.xaxis.set_major_formatter(lambda x, _pos: f"{_tr_num(x, 1)}°D")
        ax.yaxis.set_major_formatter(lambda y, _pos: f"{_tr_num(y, 1)}°K")
        ax.tick_params(labelsize=7.8)
        ax.set_xlabel("Boylam (WGS84)", fontsize=8.2, labelpad=5)
        ax.set_ylabel("Enlem (WGS84)", fontsize=8.2, labelpad=5)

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
        fig.text(0.03, 0.97, title_text, fontsize=11.5, fontweight="bold", color=p["ana"], va="top")
        fig.text(0.03, 0.922, subtitle_text, fontsize=8.2, color=p["ikincil_metin"], va="top")

        legend_items = [
            Line2D([0], [0], marker="o", color="none", markerfacecolor=p["ust"], markeredgecolor=p["arka_plan"], markersize=7.5, label=f"1,00 üstü ({count_ust})"),
            Line2D([0], [0], marker="o", color="none", markerfacecolor=p["orta"], markeredgecolor=p["arka_plan"], markersize=7.5, label=f"Ortalama = 1,00 ({count_orta})"),
            Line2D([0], [0], marker="o", color="none", markerfacecolor=p["alt"], markeredgecolor=p["arka_plan"], markersize=7.5, label=f"1,00 altı ({count_alt})"),
        ]
        if is_subset:
            legend_items.append(
                Line2D([0], [0], marker="o", color="none", markerfacecolor=p["arka_plan"], markeredgecolor=p["sinir"], markersize=6.5, label="Kapsam dışı TR61 ilçesi")
            )
        ax.legend(
            handles=legend_items,
            loc="lower left",
            bbox_to_anchor=(0.0, 1.015),
            ncol=len(legend_items),
            frameon=False,
            fontsize=7.6,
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
