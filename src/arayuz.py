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

from acp_cekirdek import load_config, resolve_agent_command  # noqa: E402
from acp_zincir import DEFAULT_USER_TASK, run_chain  # noqa: E402


class UiBridge:
    """Arka plan ACP zinciri ile Streamlit arayüzü arasında güvenli durum/izin köprüsü."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.running = False
        self.finished = False
        self.error: Optional[str] = None
        self.active_agent_role: Optional[str] = None
        self.current_tur: int = 0
        self.max_tur: int = 2
        self.events: List[Dict[str, Any]] = []
        self.stream_buffer: str = ""
        self.pending_permission: Optional[Dict[str, Any]] = None
        self.permission_decision: Optional[Dict[str, Any]] = None
        self.permission_event = threading.Event()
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
        self.permission_event.clear()
        with self.lock:
            self.permission_decision = None
            self.pending_permission = params

        # Kullanıcı UI üzerinden Onayla/Reddet butonuna basana kadar bekle
        self.permission_event.wait()

        with self.lock:
            decision = self.permission_decision or {"outcome": {"outcome": "cancelled"}}
            self.pending_permission = None
            self.permission_decision = None
            return decision

    def submit_decision(self, allow: bool) -> None:
        with self.lock:
            option_id = "allow_once" if allow else "reject_once"
            self.permission_decision = {
                "outcome": {"outcome": "selected", "optionId": option_id}
            }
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

    # ── 1. İş Girişi ve Araç Seçimi ────────────────────────────────────────────
    with st.sidebar:
        st.header("1. Araç ve Çalıştırma Ayarları")
        agent_keys = list(agents_cfg.keys())
        default_idx = agent_keys.index(config["active_agent"]) if config["active_agent"] in agent_keys else 0
        selected_agent = st.selectbox("Zed ACP Aracı", agent_keys, index=default_idx)

        try:
            _, resolved_cmd, agent_meta = resolve_agent_command(config, selected_agent, repo_root=_REPO_ROOT)
            st.success(f"Hazır: `{agent_meta.get('title', selected_agent)}`")
            st.code(" ".join(resolved_cmd), language="bash")
            tool_ready = True
        except FileNotFoundError as exc:
            st.warning(str(exc))
            tool_ready = False

        has_playwright = importlib.util.find_spec("playwright") is not None
        default_source = str(chain_cfg.get("default_source", "tr61-arsiv"))
        if default_source == "afad" and not has_playwright:
            default_source = "kandilli"
        source_options = ["tr61-arsiv", "afad", "kandilli"]
        source_idx = source_options.index(default_source) if default_source in source_options else 0
        source_choice = st.selectbox("Ajan 1 Web Kaynağı", source_options, index=source_idx)
        if source_choice == "afad" and not has_playwright:
            st.warning("`playwright` paketi kurulu görünmüyor; AFAD tarayıcı akışı için `playwright` + Chromium gereklidir.")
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
        )

    st.subheader("1. İş Girişi")
    user_task = st.text_area("Programa verilecek tek iş", value=DEFAULT_USER_TASK, height=80)

    bridge: Optional[UiBridge] = st.session_state.bridge
    is_running = bool(bridge and bridge.running and not bridge.finished)

    col_run, col_info = st.columns([1, 3])
    with col_run:
        start_clicked = st.button("Zinciri Başlat", type="primary", disabled=(is_running or not tool_ready))
    with col_info:
        if not tool_ready:
            st.info("Seçili Zed ACP aracı bu makinede kurulu değil. Soldan kurulu olanı (`codex`) seçin.")

    if start_clicked:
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
                    max_red_turu_override=max_tur,
                    initial_ajan1_override=initial_override,
                    permission_handler=new_bridge.request_permission,
                    event_callback=new_bridge.on_event,
                    require_step_permission=require_step_gate,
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
            with st.container(border=True):
                st.warning(f"**İzin İsteği:** {tool_call.get('title', 'Araç çalıştırma')}")
                if tool_call.get("rawInput"):
                    st.json(tool_call["rawInput"])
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

    if selected_saved != "(Seçiniz)":
        saved_path = runs_dir / selected_saved / "oturum_birlesik.json"
        if saved_path.exists():
            active_record = json.loads(saved_path.read_text(encoding="utf-8"))

    # ── 4. Sonuç ve Birleşik Oturum Kaydı ──────────────────────────────────────
    if active_record is not None:
        st.subheader("4. Sonuç ve Birleşik Oturum Kaydı")
        status = active_record.get("status")
        if status == "approved":
            st.success(f"Durum: ONAYLANDI — {active_record.get('status_reason')}")
        elif status == "max_retry_reached":
            st.warning(f"Durum: ÜST SINIRDA KONTROLLÜ DURUŞ — {active_record.get('status_reason')}")
        else:
            st.error(f"Durum: {status} — {active_record.get('status_reason')}")

        if active_record.get("final_report_markdown"):
            st.markdown("### Nihai Yönetici Raporu")
            st.markdown(active_record["final_report_markdown"])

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
