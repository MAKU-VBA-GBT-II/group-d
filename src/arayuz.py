#!/usr/bin/env python3
"""
EMİN SİGORTA (Grup D) — Çekirdek ve Arayüz: Streamlit Etkileşimli 3 Ajanlı Zed ACP Arayüzü.

Duyuru 12 dört bileşen şartı:
1. İş girişi ve araç seçimi (config.json üzerinden Zed ACP arka planı değiştirilebilir)
2. Canlı ilerleme (Ajan 1 -> Ajan 2 -> Ajan 3, geri gönderme turu ve canlı yanıt akışı)
3. İzin onay ekranı (araç/komut çalıştırma öncesi kullanıcı onayı / reddi)
4. Sonuç ve tek birleşik oturum kaydı (`runs/<oturum-id>/oturum_birlesik.json`)

Çalıştırma:
    streamlit run src/arayuz.py
"""

from __future__ import annotations

import importlib.util
import json
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import streamlit as st

_SRC_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _SRC_DIR.parent
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from acp_cekirdek import load_config, redact_log_value, resolve_agent_command, select_permission_decision  # noqa: E402
from acp_zincir import DEFAULT_TR61_TASK, DEFAULT_USER_TASK, run_chain  # noqa: E402
from ajan2_tr61 import PolicyValidationError  # noqa: E402
from tr61_rapor import (  # noqa: E402
    extract_tr61_display_bundle,
    format_decision_distribution,
    format_policy_meta_parts,
    format_tr_number,
    generate_tr61_district_pdf,
    inspect_policy_catalog,
    prepare_policy_csv_for_chain,
)


TR_TABLE_NUMBER_FORMATS: Dict[str, str] = {
    "Nüfus katkısı (puan)": ".3f",
    "Risk Skoru": ".1f",
    "Katsayı": ".2f",
    "PGA 475y (g)": ".3f",
    "En Yakın Fay (km)": ".2f",
    "Maks. Büyüklük": ".1f",
}


def _to_float_or_none(val: Any, *, ndigits: Optional[int] = None) -> Optional[float]:
    if val is None or val == "":
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    return round(num, ndigits) if ndigits is not None else num


def build_tr61_display_rows(
    rows: List[Dict[str, Any]],
    *,
    is_relative_coeff: bool,
    has_decisions: bool,
) -> List[Dict[str, Any]]:
    """TR61 özet tablosu satırlarını sayısal sütun türlerini koruyarak hazırlar."""
    has_district_recs = any(str(r.get("police_onerisi") or "").strip() for r in rows)
    display_rows: List[Dict[str, Any]] = []
    for r in rows:
        v2_clean: Dict[str, Any] = {}
        for k, v in r.get("v2_ozet", {}).items():
            if k.endswith(" TL") or (is_relative_coeff and k.endswith(" öneri")):
                continue
            v2_clean[k] = _to_float_or_none(v, ndigits=3) if k == "Nüfus katkısı (puan)" else v
        karar_ozeti = r.get("karar_ozeti") or {}
        non_zero_k = [
            f"{k.capitalize()}: {int(karar_ozeti.get(k, 0))}"
            for k in ("artır", "koru", "azalt")
            if int(karar_ozeti.get(k, 0)) > 0
        ]
        karar_val = " · ".join(non_zero_k) if non_zero_k else str(r.get("teminat_karari") or "").strip().capitalize()
        row_dict = {
            "İl": r["il_anahtari"],
            "İlçe": r["ilce"],
            **v2_clean,
            "Poliçe Sayısı": r["police_sayisi"],
            "Risk Skoru": _to_float_or_none(r.get("risk_skoru"), ndigits=1),
            "Katsayı": _to_float_or_none(r.get("prim_katsayisi"), ndigits=2),
            **({"Katsayı Açıklaması": r.get("katsayi_aciklama", "")} if is_relative_coeff else {}),
            **({"Karar": karar_val or "—"} if has_decisions else {}),
            **({"Teminat Önerisi": str(r.get("police_onerisi") or "").strip() or "—"} if has_district_recs else {}),
            "PGA 475y (g)": _to_float_or_none(r.get("pga_475_g")),
            "En Yakın Fay (km)": _to_float_or_none(r.get("en_yakin_fay_km")),
            "25 km Fay Sayısı": r["fay_sayisi_25km"],
            "Tarihsel Deprem": r["deprem_sayisi"],
            "Son 10 Yıl": r["son_10_yil_deprem_sayisi"],
            "Maks. Büyüklük": _to_float_or_none(r.get("maks_buyukluk"), ndigits=1),
        }
        display_rows.append(row_dict)
    return display_rows


def style_tr61_dataframe(df: Any, *, is_relative_coeff: bool):
    """Sayısal DataFrame'e yalnızca gösterimde Türkçe ondalık biçimi ve renk vurgusu uygular."""
    def _coeff_css(val: Any) -> str:
        try:
            num = round(float(str(val).strip().replace(",", ".")), 2)
        except (TypeError, ValueError):
            return ""
        if num < 1.0:
            return "background-color: #E5F0F6; color: #0B6699; font-weight: 600;"
        if num > 1.0:
            return "background-color: #FAEBE4; color: #BF4F26; font-weight: 600;"
        return "background-color: #F3F5F6; color: #5B6870; font-weight: 600;"

    def _decision_css(val: Any) -> str:
        s = str(val or "").strip().lower()
        if s.startswith("artır") and "koru" not in s and "azalt" not in s:
            return "background-color: #FAEBE4; color: #BF4F26; font-weight: 600;"
        if s.startswith("koru") and "artır" not in s and "azalt" not in s:
            return "background-color: #F3F5F6; color: #5B6870; font-weight: 600;"
        if s.startswith("azalt") and "artır" not in s and "koru" not in s:
            return "background-color: #E5F0F6; color: #0B6699; font-weight: 600;"
        if "artır" in s:
            return "background-color: #FAEBE4; color: #BF4F26; font-weight: 600;"
        if "azalt" in s:
            return "background-color: #E5F0F6; color: #0B6699; font-weight: 600;"
        if "koru" in s:
            return "background-color: #F3F5F6; color: #5B6870; font-weight: 600;"
        return ""

    styler = df.style
    fmt_map = {
        col: (lambda v, f=fmt: format_tr_number(v, f))
        for col, fmt in TR_TABLE_NUMBER_FORMATS.items()
        if col in df.columns
    }
    if fmt_map:
        styler = styler.format(fmt_map)
    if is_relative_coeff and "Katsayı" in df.columns:
        styler = styler.map(_coeff_css, subset=["Katsayı"])
    if "Karar" in df.columns:
        styler = styler.map(_decision_css, subset=["Karar"])
    return styler


class UiBridge:
    """Arka plan ACP zinciri ile Streamlit arayüzü arasında güvenli durum/izin köprüsü."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.running = False
        self.finished = False
        self.cancelled = False
        self.error: Optional[str] = None
        self.active_agent_role: Optional[str] = None
        self.current_tur: int = 0
        self.max_tur: int = 2
        self.events: List[Dict[str, Any]] = []
        self.stream_buffer: str = ""
        self.pending_permission: Optional[Dict[str, Any]] = None
        self.permission_decision: Optional[Dict[str, Any]] = None
        self.permission_event = threading.Event()
        self.cancel_event = threading.Event()
        self.result: Optional[Dict[str, Any]] = None

    def on_event(self, evt: Dict[str, Any]) -> None:
        with self.lock:
            t = evt.get("type")
            if t == "step_start":
                self.active_agent_role = evt.get("agent")
                self.current_tur = int(evt.get("tur", 0))
                self.max_tur = int(evt.get("max_tur", 2))
                self.stream_buffer += f"\n\n--- [{self.active_agent_role.upper()} | Tur {self.current_tur}] ---\n"
            elif t == "stream":
                self.stream_buffer += str(evt.get("text", ""))
            elif t == "retry":
                self.current_tur = int(evt.get("tur", self.current_tur))
            elif t == "chain_end":
                self.active_agent_role = None
            if t != "stream":
                self.events.append(evt)

    def request_permission(self, params: Dict[str, Any]) -> Dict[str, Any]:
        if self.cancel_event.is_set():
            return {"outcome": {"outcome": "cancelled"}}
        self.permission_event.clear()
        with self.lock:
            self.permission_decision = None
            self.pending_permission = params

        # Kullanıcı UI üzerinden Onayla/Reddet veya İptal butonuna basana kadar bekle
        self.permission_event.wait()

        with self.lock:
            if self.cancel_event.is_set():
                decision = {"outcome": {"outcome": "cancelled"}}
            else:
                decision = self.permission_decision or {"outcome": {"outcome": "cancelled"}}
            self.pending_permission = None
            self.permission_decision = None
            return decision

    def submit_decision(self, allow: bool) -> None:
        with self.lock:
            options = (self.pending_permission or {}).get("options") or []
            self.permission_decision = select_permission_decision(options, allow)
        self.permission_event.set()

    def submit_cancel(self) -> None:
        with self.lock:
            self.cancelled = True
            self.permission_decision = {"outcome": {"outcome": "cancelled"}}
        self.cancel_event.set()
        self.permission_event.set()


def _list_saved_runs(runs_dir: Path) -> List[Path]:
    if not runs_dir.exists():
        return []
    return sorted(runs_dir.glob("*/oturum_birlesik.json"), key=lambda p: p.stat().st_mtime, reverse=True)


def main() -> None:
    st.set_page_config(page_title="EMİN SİGORTA — Zed ACP Çekirdek", layout="wide")
    st.title("EMİN SİGORTA — Çok Ajanlı Zed ACP Kontrol Paneli")
    st.caption("Çekirdek ve Arayüz (`Ajan 1 → Ajan 2 → Ajan 3`) · Sıfır API Anahtarı · Birleşik Oturum Kaydı")

    config_path = _REPO_ROOT / "config.json"
    config = load_config(config_path)
    agents_cfg = config.get("agents", {})
    chain_cfg = config.get("chain", {})
    runs_dir = (_REPO_ROOT / config.get("session", {}).get("runs_dir", "runs")).resolve()

    if "bridge" not in st.session_state:
        st.session_state.bridge = None
    if st.session_state.pop("_reset_saved_run", False):
        st.session_state["saved_run_select"] = "(Seçiniz)"

    def _on_start_chain_click() -> None:
        st.session_state["saved_run_select"] = "(Seçiniz)"
        st.session_state["bridge"] = None

    def _on_saved_run_select() -> None:
        if st.session_state.get("saved_run_select", "(Seçiniz)") != "(Seçiniz)":
            st.session_state["bridge"] = None

    # ── 1. İş Girişi ve Araç Seçimi ────────────────────────────────────────────
    with st.sidebar:
        st.header("1. Araç ve Çalıştırma Ayarları")
        agent_keys = list(agents_cfg.keys())
        default_idx = agent_keys.index(config["active_agent"]) if config["active_agent"] in agent_keys else 0
        selected_agent = st.selectbox("Zed ACP Aracı", agent_keys, index=default_idx)

        try:
            _, resolved_cmd, agent_meta = resolve_agent_command(config, selected_agent, repo_root=_REPO_ROOT)
            st.success(f"Hazır: `{agent_meta.get('title', selected_agent)}`")
            st.code(redact_log_value(" ".join(resolved_cmd), _REPO_ROOT), language="bash")
            tool_ready = True
        except FileNotFoundError as exc:
            st.warning(str(exc))
            tool_ready = False

        has_playwright = importlib.util.find_spec("playwright") is not None
        default_source = str(chain_cfg.get("default_source", "afad"))
        if default_source == "afad" and not has_playwright:
            default_source = "kandilli"
        source_options = ["tr61-arsiv", "afad", "kandilli"]
        source_idx = source_options.index(default_source) if default_source in source_options else 0
        source_choice = st.selectbox("Ajan 1 Web Kaynağı", source_options, index=source_idx)
        if source_choice == "afad" and not has_playwright:
            st.warning("`playwright` paketi kurulu görünmüyor; AFAD tarayıcı akışı için `playwright` + Chromium gereklidir.")

        if "task_prompt_source" not in st.session_state:
            st.session_state.task_prompt_source = source_choice
            st.session_state.user_task_text = DEFAULT_TR61_TASK if source_choice == "tr61-arsiv" else DEFAULT_USER_TASK
        elif st.session_state.task_prompt_source != source_choice:
            prev_default = DEFAULT_TR61_TASK if st.session_state.task_prompt_source == "tr61-arsiv" else DEFAULT_USER_TASK
            if st.session_state.get("user_task_text", "") == prev_default:
                st.session_state.user_task_text = DEFAULT_TR61_TASK if source_choice == "tr61-arsiv" else DEFAULT_USER_TASK
            st.session_state.task_prompt_source = source_choice

        is_tr61_source = source_choice == "tr61-arsiv"
        use_v3 = is_tr61_source
        if is_tr61_source:
            st.caption("Model: **TR61 V3** (43 ilçe ortalaması 1 katsayı · poliçe teminat kararı ve önerisi)")
        st.divider()
        st.subheader("Portföy ve Kapsam (TR61 / Genel)")
        portfolio_mode = st.radio(
            "Poliçe CSV kaynağı",
            ["Örnek portföy", "Kendi poliçe CSV dosyamı yükle"],
            index=0,
        )
        uploaded_file = None
        uploaded_bytes: Optional[bytes] = None
        if portfolio_mode == "Kendi poliçe CSV dosyamı yükle":
            uploaded_file = st.file_uploader("Poliçe CSV yükle (.csv)", type=["csv"])
            if uploaded_file is not None:
                uploaded_bytes = uploaded_file.getvalue()

        default_csv_path = _REPO_ROOT / ("data/policeler-tr61.csv" if is_tr61_source else "data/policeler.csv")
        portfolio_ready = True
        selected_il_keys: List[str] = []
        selected_ilce_keys: List[tuple[str, str]] = []
        catalog_error: Optional[str] = None
        catalog: Optional[Dict[str, Any]] = None

        if portfolio_mode == "Kendi poliçe CSV dosyamı yükle" and uploaded_bytes is None:
            portfolio_ready = False
            st.info("Lütfen UTF-8 poliçe CSV dosyanızı yükleyin.")
        else:
            try:
                catalog = inspect_policy_catalog(
                    csv_path=None if uploaded_bytes is not None else default_csv_path,
                    csv_bytes=uploaded_bytes,
                    is_tr61=is_tr61_source,
                )
            except PolicyValidationError as exc:
                portfolio_ready = False
                catalog_error = str(exc)
                st.error(f"Poliçe CSV doğrulama hatası: {catalog_error}")

        if catalog is not None:
            il_labels = {k: name for k, name in catalog["iller"]}
            selected_il_keys = st.multiselect(
                "İl filtresi (boş = tümü)",
                options=[k for k, _ in catalog["iller"]],
                format_func=lambda k: f"{il_labels.get(k, k)} ({k})",
            )
            ilce_choices = [
                (il_k, ilce_k, lbl)
                for il_k, ilce_k, lbl in catalog["ilceler"]
                if not selected_il_keys or il_k in selected_il_keys
            ]
            ilce_label_map = {(a, b): lbl for a, b, lbl in ilce_choices}
            selected_ilce_keys = st.multiselect(
                "İlçe filtresi (boş = seçili illerin tümü)",
                options=[(a, b) for a, b, _ in ilce_choices],
                format_func=lambda pair: ilce_label_map.get(pair, f"{pair[0]} / {pair[1]}"),
            )
            if selected_ilce_keys:
                matching_districts = len(selected_ilce_keys)
            elif selected_il_keys:
                matching_districts = len(ilce_choices)
            else:
                matching_districts = len(catalog["district_keys"])
            if is_tr61_source:
                kapsam_onizleme = (
                    "Tam TR61 (43 ilçe)"
                    if matching_districts == 43
                    else f"Seçilen ilçeler ({matching_districts} ilçe)"
                )
                st.caption(f"Kapsam: **{kapsam_onizleme}** · Toplam portföy: **{catalog['policy_count']}** poliçe")
            else:
                st.caption(f"Portföy: **{catalog['policy_count']}** poliçe · **{matching_districts}** ilçe")

        max_records_val: Optional[int] = None
        if not is_tr61_source:
            max_records_val = int(
                st.number_input(
                    "Maksimum deprem kaydı",
                    min_value=1,
                    max_value=200,
                    value=int(chain_cfg.get("max_records", 20)),
                    step=1,
                )
            )

        max_tur = st.slider("Maksimum Geri Gönderme Turu", min_value=0, max_value=2, value=int(chain_cfg.get("max_red_turu", 2)))
        red_test_mode = st.checkbox(
            "Geri Gönderme (Red) Test Modu (ilk tur bozuk girdi ile başlar)",
            value=False,
        )
        require_step_gate = st.checkbox(
            "Her ajan adımı öncesi izin onayı iste",
            value=True,
        )

        st.divider()
        st.subheader("Kayıtlı Birleşik Oturumlar")
        saved_runs = _list_saved_runs(runs_dir)
        selected_saved = st.selectbox(
            "Geçmiş koşuyu incele",
            ["(Seçiniz)"] + [p.parent.name for p in saved_runs],
            key="saved_run_select",
            on_change=_on_saved_run_select,
        )

    st.subheader("1. İş Girişi")
    user_task = st.text_area("Programa verilecek tek iş", key="user_task_text", height=80)

    bridge: Optional[UiBridge] = st.session_state.bridge
    is_running = bool(bridge and bridge.running and not bridge.finished)

    col_run, col_cancel, col_info = st.columns([1, 1, 2])
    with col_run:
        start_clicked = st.button(
            "Zinciri Başlat",
            type="primary",
            disabled=(is_running or not tool_ready or not portfolio_ready),
            on_click=_on_start_chain_click,
            key="start_chain_btn",
            use_container_width=True,
        )
    with col_cancel:
        cancel_clicked = st.button(
            "İşlemi Durdur (İptal Et)",
            disabled=not is_running,
            use_container_width=True,
        )
    with col_info:
        if not tool_ready:
            st.info("Seçili Zed ACP aracı bu makinede kurulu değil. Soldan kurulu olanı seçin.")
        elif catalog_error:
            st.warning("Geçerli bir poliçe CSV dosyası seçilmeden zincir başlatılamaz.")

    if cancel_clicked and bridge is not None and is_running:
        bridge.submit_cancel()
        st.rerun()

    if start_clicked:
        try:
            policy_cfg = prepare_policy_csv_for_chain(
                _REPO_ROOT,
                source=source_choice,
                uploaded_bytes=uploaded_bytes,
                selected_il_keys=selected_il_keys,
                selected_ilce_keys=selected_ilce_keys,
            )
        except PolicyValidationError as exc:
            st.error(f"Poliçe CSV hazırlama hatası: {exc}")
        else:
            new_bridge = UiBridge()
            new_bridge.running = True
            st.session_state.bridge = new_bridge
            initial_override = (_REPO_ROOT / "tests" / "fixtures" / "ajan1_hatali_girdi.json") if red_test_mode else None

            def worker() -> None:
                try:
                    res = run_chain(
                        config_path=config_path,
                        user_task=user_task,
                        agent_override=selected_agent,
                        source_override=source_choice,
                        tr61_v3=use_v3,
                        tr61_v2=False,
                        max_red_turu_override=max_tur,
                        initial_ajan1_override=initial_override,
                        permission_handler=new_bridge.request_permission,
                        event_callback=new_bridge.on_event,
                        require_step_permission=require_step_gate,
                        policeler_path=policy_cfg["csv_path"],
                        referans_policeler_path=policy_cfg.get("reference_csv_path"),
                        allow_subset=policy_cfg["allow_subset"],
                        max_records_override=max_records_val,
                        scope_label=policy_cfg["scope_label"],
                        is_custom_csv=policy_cfg["is_custom_csv"],
                        cancel_event=new_bridge.cancel_event,
                    )
                    with new_bridge.lock:
                        new_bridge.result = res
                except Exception as exc:
                    with new_bridge.lock:
                        new_bridge.error = str(exc)
                finally:
                    with new_bridge.lock:
                        new_bridge.running = False
                        new_bridge.finished = True

            threading.Thread(target=worker, daemon=True).start()
            st.rerun()

    # ── 2 & 3. Canlı İlerleme ve İzin Onay Ekranı ──────────────────────────────
    active_record: Optional[Dict[str, Any]] = None
    if bridge is not None:
        with bridge.lock:
            running_now = bridge.running
            finished_now = bridge.finished
            err_now = bridge.error
            active_role = bridge.active_agent_role
            cur_tur = bridge.current_tur
            lim_tur = bridge.max_tur
            events_copy = list(bridge.events)
            stream_copy = bridge.stream_buffer
            pending_perm = bridge.pending_permission
            active_record = bridge.result

        st.subheader("2. Canlı İlerleme")
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Ajan 1", "Çalışıyor" if active_role == "ajan1" else ("Tamamlandı" if any(e.get("agent") == "ajan1" for e in events_copy) else "Bekliyor"))
        c2.metric("Ajan 2", "Çalışıyor" if active_role == "ajan2" else ("Tamamlandı" if any(e.get("agent") == "ajan2" for e in events_copy) else "Bekliyor"))
        c3.metric("Ajan 3", "Çalışıyor" if active_role == "ajan3" else ("Tamamlandı" if any(e.get("agent") == "ajan3" for e in events_copy) else "Bekliyor"))
        c4.metric("Geri Gönderme Turu", f"{cur_tur} / {lim_tur}")

        # 3. İzin Onay Ekranı
        if pending_perm is not None:
            st.subheader("3. İzin Onay Ekranı")
            tool_call = pending_perm.get("toolCall", {})
            perm_options = pending_perm.get("options") or []
            with st.container(border=True):
                st.warning(f"**İzin İsteği:** {tool_call.get('title', 'Araç çalıştırma')}")
                raw_inp = tool_call.get("rawInput")
                if raw_inp:
                    if isinstance(raw_inp, dict) and raw_inp.get("shell"):
                        st.error("Dikkat: Bu komut kabuk (`shell=True`) üzerinden çalıştırılmak isteniyor.")
                    st.json(raw_inp)
                if perm_options:
                    opt_summary = ", ".join(
                        f"{o.get('name', o.get('optionId'))} (`{o.get('kind', '?')}:{o.get('optionId')}`)"
                        for o in perm_options
                        if isinstance(o, dict)
                    )
                    st.caption(f"Adaptör seçenekleri: {opt_summary}")
                b1, b2 = st.columns(2)
                if b1.button("Onayla (İzin Ver)", type="primary", use_container_width=True):
                    bridge.submit_decision(True)
                    st.rerun()
                if b2.button("Reddet (Durdur)", use_container_width=True):
                    bridge.submit_decision(False)
                    st.rerun()

        if events_copy:
            with st.expander("Olay Akışı", expanded=running_now):
                for e in events_copy:
                    st.write(f"`{e['timestamp']}` · **{e['type']}** · { {k: v for k, v in e.items() if k not in {'timestamp', 'type', 'params', 'report_markdown'}} }")

        if stream_copy.strip():
            with st.expander("Canlı ACP Ajan Yanıt Akışı", expanded=running_now):
                st.code(stream_copy[-6000:], language="markdown")

        if err_now:
            st.error(f"Hata oluştu: {err_now}")

        if running_now and pending_perm is None:
            time.sleep(0.8)
            st.rerun()

    if selected_saved != "(Seçiniz)" and not is_running and not start_clicked and bridge is None:
        saved_path = runs_dir / selected_saved / "oturum_birlesik.json"
        if saved_path.exists():
            active_record = json.loads(saved_path.read_text(encoding="utf-8"))

    # ── 4. Sonuç ve Birleşik Oturum Kaydı ──────────────────────────────────────
    if active_record is not None:
        st.subheader("4. Sonuç ve Birleşik Oturum Kaydı")
        status = active_record.get("status")
        if status == "approved":
            st.success(f"Durum: ONAYLANDI — {active_record.get('status_reason')}")
        elif status == "cancelled":
            st.warning(f"Durum: İPTAL EDİLDİ — {active_record.get('status_reason')}")
        elif status == "max_retry_reached":
            st.warning(f"Durum: ÜST SINIRDA KONTROLLÜ DURUŞ — {active_record.get('status_reason')}")
        else:
            st.error(f"Durum: {status} — {active_record.get('status_reason')}")

        if status == "approved":
            tr61_bundle = extract_tr61_display_bundle(active_record, _REPO_ROOT)
            if tr61_bundle is not None:
                import pandas as pd

                rows = tr61_bundle["rows"]
                stats = tr61_bundle.get("summary_stats") or {}
                total_policies = sum(r["police_sayisi"] for r in rows)
                mean_risk = (sum(r["risk_skoru"] for r in rows) / len(rows)) if rows else 0.0
                m1, m2, m3, m4 = st.columns(4)
                m1.metric("Kapsam", tr61_bundle["kapsam_etiketi"])
                m2.metric("Denetlenen İlçe", len(rows))
                m3.metric("Kapsamdaki Poliçe", total_policies)
                m4.metric("Ortalama İlçe Riski", f"{mean_risk:.1f} / 100")

                c_alt = int(stats.get("below_one_count", 0))
                c_esit = int(stats.get("equal_one_count", 0))
                c_ust = int(stats.get("above_one_count", 0))
                is_relative_coeff = bool(
                    stats.get(
                        "is_relative_coeff",
                        any(r.get("katsayi_yonu") in ("altinda", "esit", "ustunde") for r in rows),
                    )
                )
                d_counts = stats.get("decision_counts") or {"artır": 0, "koru": 0, "azalt": 0}
                has_decisions = any(d_counts.values()) or any(r.get("teminat_karari") for r in rows)

                k1, k2, k3, k4 = st.columns(4)
                if is_relative_coeff:
                    k1.metric("1,00 Altı / Eşit / Üstü", f"{c_alt} / {c_esit} / {c_ust}")
                else:
                    mean_k = (sum(float(r["prim_katsayisi"]) for r in rows) / len(rows)) if rows else 1.0
                    k1.metric("Ortalama Risk Katsayısı", f"{mean_k:.2f}")
                if has_decisions:
                    k2.metric("Artır Kararı", int(d_counts.get("artır", 0)))
                    k3.metric("Koru Kararı", int(d_counts.get("koru", 0)))
                    k4.metric("Azalt Kararı", int(d_counts.get("azalt", 0)))
                else:
                    k2.metric("En Yüksek Katsayı", f"{float(stats.get('max_coeff', 1.0)):.2f}", str(stats.get("max_coeff_label", "")))
                    k3.metric("En Düşük Katsayı", f"{float(stats.get('min_coeff', 1.0)):.2f}", str(stats.get("min_coeff_label", "")))
                    k4.metric("Referans Katsayı" if is_relative_coeff else "Model", "1.00" if is_relative_coeff else str(tr61_bundle.get("model") or "tr61"))

                if tr61_bundle.get("executive_summary"):
                    st.success(f"**Yönetici Özeti:** {tr61_bundle['executive_summary']}")
                t_ozet = stats.get("teminat_ozeti") or {}
                if t_ozet:
                    st.caption(
                        f"Teminat Kapsam Özeti — Kasko deprem teminatı (Var/Yok): "
                        f"**{t_ozet.get('kasko_deprem_teminati_var', 0)} / {t_ozet.get('kasko_deprem_teminati_yok', 0)}** · "
                        f"Trafik kapsam dışı: **{t_ozet.get('trafik_kapsam_disi', 0)}** poliçe"
                    )
                st.info(tr61_bundle["disclaimer"])
                if tr61_bundle.get("nufus_kaynagi"):
                    st.caption(f'Nüfus kaynağı · [TÜİK ADNKS 2025]({tr61_bundle["nufus_kaynagi"]})')

                display_rows = build_tr61_display_rows(
                    rows,
                    is_relative_coeff=is_relative_coeff,
                    has_decisions=has_decisions,
                )

                df_display = pd.DataFrame(display_rows)
                st.markdown("### TR61 İlçe Risk, Katsayı ve Deprem/Fay Özeti")
                col_cfg = {}
                if "Teminat Önerisi" in df_display.columns:
                    col_cfg["Teminat Önerisi"] = st.column_config.TextColumn("Teminat Önerisi", width="large")
                if "Katsayı Açıklaması" in df_display.columns:
                    col_cfg["Katsayı Açıklaması"] = st.column_config.TextColumn("Katsayı Açıklaması", width="medium")
                st.dataframe(
                    style_tr61_dataframe(df_display, is_relative_coeff=is_relative_coeff),
                    use_container_width=True,
                    hide_index=True,
                    column_config=col_cfg,
                )

                # #111: Seçilen ilçeye tıklanınca/seçilince tam öneri ve poliçe bazlı öneriler kesilmeden açılır
                district_labels = [f"{r['il_anahtari']} / {r['ilce']}" for r in rows]
                if district_labels:
                    selected_district_label = st.selectbox(
                        "İlçe bazında tam teminat ve poliçe önerilerini görüntüle",
                        district_labels,
                        index=0,
                        key="district_detail_select",
                    )
                    sel_idx = district_labels.index(selected_district_label)
                    sel_row = rows[sel_idx]
                    with st.expander(f"{selected_district_label} — Tam Öneri ve Poliçe Detayı", expanded=False):
                        k_desc = f"({sel_row['katsayi_aciklama']}) " if sel_row.get("katsayi_aciklama") else ""
                        st.write(
                            f"**Katsayı:** `{float(sel_row['prim_katsayisi']):.2f}` "
                            f"{k_desc}· "
                            f"**Risk Skoru:** `{float(sel_row['risk_skoru']):.1f}/100`"
                        )
                        dist_text = format_decision_distribution(
                            sel_row.get("karar_ozeti"),
                            fallback_decision=str(sel_row.get("teminat_karari") or ""),
                        )
                        if dist_text:
                            st.write(f"**Poliçe kararlarının dağılımı:** {dist_text}")
                        ilce_oneri_txt = str(sel_row.get("police_onerisi") or "").strip()
                        if ilce_oneri_txt:
                            st.write(f"**Teminat Önerisi:** {ilce_oneri_txt}")
                        if sel_row.get("v2_ozet") and not is_relative_coeff:
                            v2o = sel_row["v2_ozet"]
                            for bname in ("DASK", "Konut", "İş Yeri"):
                                rec_txt = v2o.get(bname + " öneri")
                                if rec_txt and rec_txt != "Veri yok":
                                    st.write(f"- **{bname} ({v2o.get(bname + ' adet', 0)} poliçe):** {rec_txt}")
                        if sel_row.get("police_onerileri"):
                            st.markdown("**Poliçe Bazındaki Öneriler:**")
                            for pr in sel_row["police_onerileri"]:
                                k_tag = f" `[{pr['karar'].capitalize()}]`" if pr.get("karar") else ""
                                meta = format_policy_meta_parts(pr)
                                meta_txt = f" ({', '.join(meta)})" if meta else ""
                                oneri_suffix = f": {pr['oneri']}" if pr.get("oneri") else ""
                                st.write(
                                    f"- **{pr['police_turu']}**{meta_txt}{k_tag}{oneri_suffix}"
                                )

                pdf_bytes = generate_tr61_district_pdf(tr61_bundle)
                st.download_button(
                    label="İlçe raporunu PDF indir",
                    data=pdf_bytes,
                    file_name=f"tr61_ilce_raporu_{tr61_bundle['session_slug']}.pdf",
                    mime="application/pdf",
                    type="primary",
                )

            if active_record.get("final_report_markdown"):
                st.markdown("### Nihai Yönetici Raporu")
                st.markdown(active_record["final_report_markdown"])
        else:
            st.info("Bu koşu Ajan 3 onayıyla tamamlanmadığı için nihai rapor ve PDF çıktısı sunulmamaktadır.")

        if active_record.get("transitions"):
            st.markdown("### Ajan Geçişleri ve Geri Gönderme (Red) Döngüsü")
            st.table(active_record["transitions"])

        if active_record.get("unified_tool_trace"):
            st.markdown("### Birleşik Araç Kullanım İzi")
            st.dataframe(active_record["unified_tool_trace"], use_container_width=True)

        if active_record.get("permissions"):
            st.markdown("### İzin Kararları")
            st.dataframe(active_record["permissions"], use_container_width=True)

        with st.expander("Tam Birleşik Oturum JSON Kaydı"):
            st.json(active_record)


if __name__ == "__main__":
    main()
