#!/usr/bin/env python3
"""
EMİN SİGORTA (Grup D) — Çekirdek ve Arayüz: Üç Ajanlı Zed ACP Zinciri ve Geri Gönderme Orkestratörü.

Duyuru 12 (İnşa Haftası 2) kapsamında:
- Kullanıcıdan tek bir iş alır,
- `config.json` içinden seçilen Zed ACP aracıyla `Ajan 1 -> Ajan 2 -> Ajan 3` zincirini sırayla çalıştırır,
- Ara mesajları `docs/mesaj-bicimi.md` sözleşmesine göre doğrular,
- Ajan 2 veya Ajan 3'ten gelen `red` zarfını okuyup hedef ajanı gerekçesiyle yeniden çalıştırır
  (en fazla `max_red_turu` = 2 tur; sınır aşılırsa çökmeden kontrollü durur),
- İzin isteklerini yönetir ve tüm adımların araç/komut/izin izlerini `runs/<oturum-id>/` ve `logs/`
  altında tek birleşik oturum kaydında toplar.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

_SRC_DIR = Path(__file__).resolve().parent
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from acp_cekirdek import (  # noqa: E402
    ChainCancelledError,
    SessionLogger,
    ZedAcpClient,
    default_permission_prompt,
    is_permission_allowed,
    load_config,
    redact_log_value,
    resolve_agent_command,
    safe_print,
    utc_now_iso,
    validate_agent_message,
    validate_rejection_envelope,
)

DEFAULT_USER_TASK = (
    "AFAD veya Kandilli açık kaynaklarından güncel deprem verilerini topla, "
    "250 şirket poliçemizle (data/policeler.csv) eşleştirip bölgesel risk ve dinamik prim katsayılarını hesapla, "
    "ardından denetimden geçirerek nihai yönetici raporunu üret."
)

DEFAULT_TR61_TASK = (
    "TR61 (Burdur, Isparta, Antalya) tarihsel deprem arşivi ve diri fay/tehlike verilerini topla, "
    "seçilen poliçe portföyü ile eşleştirip ilçe bazlı risk skoru, göreli katsayı ve teminat önerilerini hesapla, "
    "ardından bağımsız denetimden geçirerek nihai ilçe yönetici raporunu üret."
)


class UnifiedSessionRecorder:
    """Üç ajanlı tek bir koşudaki tüm adımları, izinleri ve araç izlerini tek kayıtta birleştirir."""

    def __init__(
        self,
        runs_dir: Path,
        logs_dir: Path,
        agent_key: str,
        command: List[str],
        user_task: str,
        max_red_turu: int,
        repo_root: Optional[Path] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.repo_root = repo_root.resolve() if repo_root else Path.cwd().resolve()
        self.run_id = str(uuid.uuid4())
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        safe_agent = re.sub(r"[^a-zA-Z0-9_-]", "_", agent_key)
        self.session_slug = f"oturum_{safe_agent}_{stamp}_{self.run_id[:8]}"
        self.run_dir = runs_dir / self.session_slug
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.logs_dir = logs_dir
        self.logs_dir.mkdir(parents=True, exist_ok=True)

        self.json_path = self.run_dir / "oturum_birlesik.json"
        self.jsonl_path = self.run_dir / "oturum_birlesik.jsonl"
        self.logs_mirror_path = self.logs_dir / f"birlesik_{self.session_slug}.json"

        self.record: Dict[str, Any] = {
            "run_id": self.run_id,
            "session_slug": self.session_slug,
            "agent_key": agent_key,
            "command": command,
            "user_task": user_task,
            "max_red_turu": max_red_turu,
            "total_red_turu": 0,
            "started_at": utc_now_iso(),
            "finished_at": None,
            "status": "running",
            "status_reason": "",
            "steps": [],
            "transitions": [],
            "unified_tool_trace": [],
            "permissions": [],
            "final_decision": None,
            "final_report_path": None,
            "final_report_markdown": None,
        }
        if metadata:
            self.record.update(metadata)

    def emit_event(self, event_type: str, data: Any) -> None:
        entry = redact_log_value(
            {"timestamp": utc_now_iso(), "event": event_type, "data": data}, self.repo_root
        )
        with self.jsonl_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def add_step(self, step_info: Dict[str, Any]) -> None:
        self.record["steps"].append(step_info)
        agent_name = step_info.get("agent", "?")
        tur = step_info.get("tur", 0)
        for tc in step_info.get("tool_calls", []):
            self.record["unified_tool_trace"].append({
                "timestamp": tc.get("timestamp") or utc_now_iso(),
                "agent": agent_name,
                "tur": tur,
                "tool": tc.get("tool"),
                "command": tc.get("title") or tc.get("command") or tc.get("path"),
                "status": tc.get("status"),
                "exit_code": tc.get("exit_code"),
            })
        for perm in step_info.get("permissions", []):
            self.record["permissions"].append({"agent": agent_name, "tur": tur, **perm})
        self.emit_event("step_completed", {"agent": agent_name, "tur": tur, "status": step_info.get("status")})

    def add_transition(self, from_agent: str, to_agent: str, kind: str, tur: int, detail: str = "") -> None:
        item = {
            "timestamp": utc_now_iso(),
            "from": from_agent,
            "to": to_agent,
            "kind": kind,
            "tur": tur,
            "detail": detail,
        }
        self.record["transitions"].append(item)
        self.emit_event("transition", item)

    def finalize(
        self,
        status: str,
        status_reason: str,
        final_decision: Optional[Dict[str, Any]] = None,
        final_report_path: Optional[str] = None,
        final_report_markdown: Optional[str] = None,
    ) -> Path:
        self.record["finished_at"] = utc_now_iso()
        self.record["status"] = status
        self.record["status_reason"] = status_reason
        self.record["final_decision"] = final_decision
        self.record["final_report_path"] = final_report_path
        self.record["final_report_markdown"] = final_report_markdown

        payload_text = json.dumps(redact_log_value(self.record, self.repo_root), ensure_ascii=False, indent=2) + "\n"
        self.json_path.write_text(payload_text, encoding="utf-8")
        self.logs_mirror_path.write_text(payload_text, encoding="utf-8")
        self.emit_event("chain_finished", {"status": status, "reason": status_reason})
        return self.json_path


def _build_ajan1_prompt(
    user_task: str,
    source: str,
    out_rel: str,
    run_id: str,
    seq: int,
    max_records: int,
    red_rel: Optional[str] = None,
    tur: int = 0,
    max_tur: int = 2,
) -> str:
    red_part = ""
    if red_rel:
        red_part = (
            f" Önceki adımdan dönen red zarfı `{red_rel}` dosyasındadır; "
            f"bu geri gönderme turudur (`--red-zarfi {red_rel} --tur {tur} --max-tur {max_tur}`)."
        )
    py_hint = f" (Kabukta `python` PATH içinde değilse `{sys.executable}` çalıştırıcısını kullan.)"
    if source == "tr61-arsiv":
        cmd = (
            f"python src/ajan1_toplayici.py --source tr61-arsiv --region TR61 "
            f"--output {out_rel} --run-id {run_id} --seq {seq}"
        )
    else:
        cmd = (
            f"python src/ajan1_toplayici.py --source {source} "
            f"--output {out_rel} --max-records {max_records} --run-id {run_id} --seq {seq}"
        )
    if red_rel:
        cmd += f" --red-zarfi {red_rel} --tur {tur} --max-tur {max_tur}"
    return (
        f"Sen EMİN SİGORTA Ajan 1 (Web Veri Toplayıcı) rolündesin. "
        f"Kullanıcı görevi: \"{user_task}\". "
        f"Önce `skills/ajan1-alma/SKILL.md`, `skills/ajan1-isleme/SKILL.md` ve `skills/ajan1-teslim/SKILL.md` dosyalarını oku.{red_part} "
        f"Beceri dosyalarını okuduktan sonra bu adımda yalnızca aşağıdaki komutu çalıştır; test paketi (`unittest`) çalıştırma ve üretilen büyük çıktı JSON dosyasını (`{out_rel}`) satır satır okuma, Çekirdek sözleşme doğrulamasını otomatik yapar.\n"
        f"`{cmd}`\n"
        f"{py_hint}\n"
        f"`{out_rel}` dosyası üretildikten sonra sonucu kısaca (en fazla 3 cümle) Türkçe özetle."
    )


def _ajan2_policy_path(source: str) -> str:
    return "data/policeler-tr61.csv" if source == "tr61-arsiv" else "data/policeler.csv"


def _build_ajan2_prompt(
    user_task: str,
    in_rel: str,
    out_rel: str,
    red_rel: str,
    incoming_red_rel: Optional[str] = None,
    *,
    source: str = "afad",
    policeler_rel: Optional[str] = None,
    allow_subset: bool = False,
    tr61_v2: bool = False,
    tr61_v3: bool = False,
    referans_policeler_rel: Optional[str] = None,
) -> str:
    py_hint = f" (Kabukta `python` PATH içinde değilse `{sys.executable}` çalıştırıcısını kullan.)"
    red_part = ""
    if incoming_red_rel:
        red_part = (
            f" Ajan 3'ten gelen red zarfı `{incoming_red_rel}` dosyasındadır; "
            f"önce bu red gerekçesini ve `sorunlu_alanlar` listesini oku ve düzeltmeyi gözeterek yeniden analiz et."
        )
    policy_arg = policeler_rel or _ajan2_policy_path(source)
    subset_arg = " --allow-subset" if allow_subset else ""
    if tr61_v3 and source == "tr61-arsiv":
        subset_arg += " --tr61-v3"
        if referans_policeler_rel:
            subset_arg += f" --referans-policeler {referans_policeler_rel}"
    elif tr61_v2 and source == "tr61-arsiv":
        subset_arg += " --tr61-v2"

    analiz_cmd = (
        f"python src/ajan2_analiz.py --input {in_rel} --policeler {policy_arg} "
        f"--output {out_rel} --red-output {red_rel}{subset_arg}"
    )

    if tr61_v3 and source == "tr61-arsiv":
        oneri_klasoru = f"{Path(out_rel).parent.as_posix()}/oneri"
        ortak_args = (
            f"--input {out_rel} --ajan1-input {in_rel} "
            f"--policeler {policy_arg} --klasor {oneri_klasoru}"
        )
        if incoming_red_rel:
            oneri_adimi = (
                f"2. Sorun öneri cümlelerindeyse mevcut `{oneri_klasoru}` klasöründe yalnızca sorunlu `cumle_N.json` dosyalarını düzeltip "
                f"`python src/ajan2_oneri.py denetle {ortak_args}` ve `python src/ajan2_oneri.py ekle {ortak_args}` komutlarını çalıştır "
                f"(gerekirse önce `hazirla` ile parçaları üret). Öneriler eklenmeden ve `oneri_durumu.durum` = `tamam` olmadan adımı bitirme.\n"
            )
        else:
            oneri_adimi = (
                f"2. `{out_rel}` başarıyla üretildiyse `skills/ajan2-teminat-onerisi/SKILL.md` adımlarını uygula (`ORTAK`: `{ortak_args}`):\n"
                f"   - `python src/ajan2_oneri.py hazirla {ortak_args}` komutunu çalıştır.\n"
                f"   - Her `bilgi_N.json` parçası için cümleleri yazıp `cumle_N.json` olarak kaydet ve `python src/ajan2_oneri.py denetle {ortak_args} --parca N` ile doğrula.\n"
                f"   - Tüm parçalar uygun çıkınca `python src/ajan2_oneri.py ekle {ortak_args}` komutuyla önerileri `{out_rel}` içine ekle (`oneri_durumu.durum` = `tamam`).\n"
            )
        return (
            f"Sen EMİN SİGORTA Ajan 2 (Veri İşleme ve Eşleme) rolündesin. "
            f"Kullanıcı görevi: \"{user_task}\". "
            f"Önce `skills/ajan2-alma/SKILL.md`, `skills/ajan2-isleme/SKILL.md`, `skills/ajan2-teminat-onerisi/SKILL.md` ve `skills/ajan2-teslim/SKILL.md` dosyalarını oku.{red_part} "
            f"Beceri dosyalarını okuduktan sonra büyük girdi/çıktı JSON dosyalarını satır satır okumadan, test paketi (`unittest`) çalıştırmadan aşağıdaki akışı uygula:\n"
            f"1. İlk olarak `{analiz_cmd}` komutunu çalıştır. Exit code 1 dönerse `{red_rel}` red zarfı yazılmıştır; sonraki adımlara geçme ve red sonucunu özetle.\n"
            f"{oneri_adimi}"
            f"{py_hint}\n"
            f"Çıktı veya red sonucunu kısaca (en fazla 3 cümle) Türkçe özetle."
        )

    return (
        f"Sen EMİN SİGORTA Ajan 2 (Veri İşleme ve Eşleme) rolündesin. "
        f"Kullanıcı görevi: \"{user_task}\". "
        f"Önce `skills/ajan2-alma/SKILL.md`, `skills/ajan2-isleme/SKILL.md` ve `skills/ajan2-teslim/SKILL.md` dosyalarını oku.{red_part} "
        f"Beceri dosyalarını okuduktan sonra bu adımda yalnızca aşağıdaki komutu çalıştır; test paketi (`unittest`) çalıştırma ve büyük girdi/çıktı JSON dosyalarını satır satır okuma, Çekirdek sözleşme doğrulamasını otomatik yapar.\n"
        f"`{analiz_cmd}`\n"
        f"{py_hint}\n"
        f"Komut exit code 1 dönerse `{red_rel}` red zarfını yazmış demektir; bunu hata olarak gizleme. "
        f"Çıktı veya red sonucunu kısaca (en fazla 3 cümle) Türkçe özetle."
    )


def _build_ajan3_prompt(user_task: str, in_rel: str, source_rel: str, decision_rel: str, report_rel: str, police_arg: str = "") -> str:
    py_hint = f" (Kabukta `python` PATH içinde değilse `{sys.executable}` çalıştırıcısını kullan.)"
    return (
        f"Sen EMİN SİGORTA Ajan 3 (Denetim ve Nihai Rapor) rolündesin. "
        f"Kullanıcı görevi: \"{user_task}\". "
        f"Önce `skills/ajan3-alma/SKILL.md`, `skills/ajan3-isleme/SKILL.md` ve `skills/ajan3-teslim/SKILL.md` dosyalarını oku. "
        f"Beceri dosyalarını okuduktan sonra bu adımda yalnızca aşağıdaki komutu çalıştır; test paketi (`unittest`) çalıştırma ve büyük girdi JSON dosyalarını satır satır okuma.\n"
        f"`python src/ajan3_denetim.py --input {in_rel} --ajan1-input {source_rel}{police_arg} --decision {decision_rel} --report {report_rel}`\n"
        f"{py_hint}\n"
        f"Denetim sonucunu (`onay` veya `red` ve varsa gerekçeyi) kısaca (en fazla 3 cümle) Türkçe özetle."
    )


def _rel_or_abs(path: Path, base: Path) -> str:
    """Path base altındaysa POSIX göreli yolunu, değilse tam yolunu döndürür."""
    try:
        return path.resolve().relative_to(base.resolve()).as_posix()
    except ValueError:
        return str(path.resolve())


def run_chain(
    config_path: Path,
    user_task: str = DEFAULT_USER_TASK,
    agent_override: Optional[str] = None,
    source_override: Optional[str] = None,
    max_red_turu_override: Optional[int] = None,
    initial_ajan1_override: Optional[Path] = None,
    permission_handler: Callable[[Dict[str, Any]], Dict[str, Any]] = default_permission_prompt,
    event_callback: Optional[Callable[[Dict[str, Any]], None]] = None,
    require_step_permission: bool = True,
    command_override: Optional[List[str]] = None,
    policeler_path: Optional[Path] = None,
    allow_subset: bool = False,
    tr61_v2: Optional[bool] = None,
    tr61_v3: Optional[bool] = None,
    referans_policeler_path: Optional[Path] = None,
    max_records_override: Optional[int] = None,
    scope_label: Optional[str] = None,
    is_custom_csv: bool = False,
    cancel_event: Optional[threading.Event] = None,
    session_mode_override: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Ajan 1 -> Ajan 2 -> Ajan 3 zincirini Zed ACP üzerinden üst limitli red döngüsüyle yürütür.
    """
    config = load_config(config_path)
    repo_root = config_path.resolve().parent
    session_cfg = config.get("session", {})
    chain_cfg = config.get("chain", {})

    cwd = (repo_root / session_cfg.get("cwd", ".")).resolve()
    logs_dir = (repo_root / session_cfg.get("logs_dir", "logs")).resolve()
    runs_dir = (repo_root / session_cfg.get("runs_dir", "runs")).resolve()
    timeout_sec = int(session_cfg.get("timeout_sec", 300))

    max_red_turu = int(
        max_red_turu_override
        if max_red_turu_override is not None
        else chain_cfg.get("max_red_turu", 2)
    )
    if max_red_turu < 0 or max_red_turu > 2:
        raise ValueError("Duyuru 12 gereği geri gönderme üst sınırı 0..2 aralığında olmalıdır.")

    source = source_override or chain_cfg.get("default_source", "afad")
    if tr61_v2 is True and tr61_v3 is True:
        raise ValueError("tr61_v2 ve tr61_v3 aynı anda seçilemez")
    if tr61_v2 is True and source != "tr61-arsiv":
        raise ValueError("V2 yalnızca tr61-arsiv kaynağıyla kullanılabilir")
    if tr61_v3 is True and source != "tr61-arsiv":
        raise ValueError("V3 yalnızca tr61-arsiv kaynağıyla kullanılabilir")

    if source != "tr61-arsiv":
        tr61_v2 = False
        tr61_v3 = False
    elif tr61_v2 is True:
        tr61_v3 = False
    elif tr61_v3 is True:
        tr61_v2 = False
    elif tr61_v3 is False:
        if tr61_v2 is None:
            tr61_v2 = bool(chain_cfg.get("tr61_v2", False))
    elif tr61_v2 is False:
        tr61_v3 = False
    else:
        # Ne V2 ne V3 açıkça geçilmişse config belirler (config.json varsayılanı: tr61_v3=true).
        if "tr61_v3" in chain_cfg:
            tr61_v3 = bool(chain_cfg.get("tr61_v3", False))
            tr61_v2 = False if tr61_v3 else bool(chain_cfg.get("tr61_v2", False))
        else:
            tr61_v3 = False
            tr61_v2 = bool(chain_cfg.get("tr61_v2", False))

    if referans_policeler_path is not None and not tr61_v3:
        raise ValueError("--referans-policeler yalnızca TR61 V3 akışıyla kullanılabilir")

    if (tr61_v2 or tr61_v3) and user_task == DEFAULT_USER_TASK:
        user_task = DEFAULT_TR61_TASK
    if source == "tr61-arsiv":
        timeout_sec = max(timeout_sec, 300)
    max_records = int(
        max_records_override
        if max_records_override is not None
        else chain_cfg.get("max_records", 0 if source == "tr61-arsiv" else 20)
    )
    effective_policeler_rel = (
        _rel_or_abs(policeler_path, cwd)
        if policeler_path is not None
        else _ajan2_policy_path(source)
    )
    effective_ref_rel = (
        _rel_or_abs(referans_policeler_path, cwd)
        if referans_policeler_path is not None
        else None
    )

    if command_override is not None:
        agent_key = agent_override or config["active_agent"]
        command = list(command_override)
    else:
        agent_key, command, _ = resolve_agent_command(config, agent_override, repo_root=repo_root)

    recorder = UnifiedSessionRecorder(
        runs_dir=runs_dir,
        logs_dir=logs_dir,
        agent_key=agent_key,
        command=command,
        user_task=user_task,
        max_red_turu=max_red_turu,
        repo_root=cwd,
        metadata={
            "source": source,
            "policeler_path": effective_policeler_rel,
            "referans_policeler_path": effective_ref_rel,
            "allow_subset": bool(allow_subset),
            "tr61_v2": tr61_v2,
            "tr61_v3": tr61_v3,
            "scope_label": scope_label or ("Seçilen ilçeler" if allow_subset else ("Tam TR61 (43 ilçe)" if source == "tr61-arsiv" else "Genel portföy")),
            "is_custom_csv": bool(is_custom_csv),
            "ajan1_artifact_path": None,
            "ajan2_artifact_path": None,
        },
    )

    def notify(kind: str, **payload: Any) -> None:
        evt = {"timestamp": utc_now_iso(), "type": kind, **payload}
        recorder.emit_event(f"ui_{kind}", payload)
        if event_callback is not None:
            event_callback(evt)

    notify(
        "chain_start",
        run_id=recorder.run_id,
        session_slug=recorder.session_slug,
        agent_key=agent_key,
        max_red_turu=max_red_turu,
        user_task=user_task,
    )

    def _run_acp_step(
        step_no: int,
        agent_role: str,
        tur: int,
        prompt_text: str,
        gate_cmd_desc: str,
        total_timeout_sec: Optional[int] = None,
    ) -> Dict[str, Any]:
        if cancel_event is not None and cancel_event.is_set():
            raise ChainCancelledError("Kullanıcı işlemi iptal etti.")
        started_at = utc_now_iso()
        notify("step_start", step_no=step_no, agent=agent_role, tur=tur, max_tur=max_red_turu)

        step_permissions: List[Dict[str, Any]] = []
        if require_step_permission:
            gate_params = {
                "sessionId": recorder.run_id,
                "toolCall": {
                    "toolCallId": f"gate-{step_no}-{agent_role}",
                    "title": f"{agent_role.upper()} (Tur {tur}) araç/komut çalıştırma izni",
                    "kind": "execute",
                    "rawInput": {"agent": agent_role, "tur": tur, "command": gate_cmd_desc},
                },
                "options": [
                    {"optionId": "allow_once", "name": "Onayla ve ajanı çalıştır", "kind": "allow_once"},
                    {"optionId": "reject_once", "name": "Reddet ve durdur", "kind": "reject_once"},
                ],
            }
            notify("permission_request", agent=agent_role, tur=tur, params=gate_params)
            gate_decision = permission_handler(gate_params)
            notify("permission_decision", agent=agent_role, tur=tur, decision=gate_decision)
            if cancel_event is not None and cancel_event.is_set():
                raise ChainCancelledError("Kullanıcı işlemi iptal etti.")
            step_permissions.append({
                "timestamp": utc_now_iso(),
                "source": "cekirdek_step_gate",
                "title": gate_params["toolCall"]["title"],
                "options": [o["optionId"] for o in gate_params["options"]],
                "decision": gate_decision,
            })
            if not is_permission_allowed(gate_decision):
                return {
                    "step_no": step_no,
                    "agent": agent_role,
                    "tur": tur,
                    "started_at": started_at,
                    "finished_at": utc_now_iso(),
                    "status": "rejected_by_user",
                    "acp_session_id": None,
                    "assistant_output": "Kullanıcı araç çalıştırma iznini reddetti.",
                    "tool_calls": [],
                    "permissions": step_permissions,
                    "step_log_path": None,
                }

        step_logger = SessionLogger(
            logs_dir=recorder.run_dir / "adim_loglari",
            agent_key=f"{agent_key}_{agent_role}_t{tur}",
            command=command,
            cwd=cwd,
        )

        def wrapped_permission(params: Dict[str, Any]) -> Dict[str, Any]:
            notify("permission_request", agent=agent_role, tur=tur, params=params)
            decision = permission_handler(params)
            notify("permission_decision", agent=agent_role, tur=tur, decision=decision)
            if cancel_event is not None and cancel_event.is_set():
                raise ChainCancelledError("Kullanıcı işlemi iptal etti.")
            return decision

        def stream_cb(chunk: str) -> None:
            notify("stream", agent=agent_role, tur=tur, text=chunk)

        def tool_cb(tc: Dict[str, Any]) -> None:
            notify("tool_call", agent=agent_role, tur=tur, tool_call=tc)

        client_kwargs: Dict[str, Any] = {
            "command": command,
            "cwd": cwd,
            "logger": step_logger,
            "permission_handler": wrapped_permission,
            "stream_printer": stream_cb,
            "tool_callback": tool_cb,
            "timeout_sec": timeout_sec,
            "cancel_event": cancel_event,
        }
        if total_timeout_sec is not None:
            client_kwargs["max_total_timeout_sec"] = total_timeout_sec
        client = ZedAcpClient(**client_kwargs)
        # Issue #91: Varsayılan olarak `agent-full-access` moduna geçilmez; böylece araç bazlı
        # `session/request_permission` izin akışı devrede kalır.
        requested_mode = session_mode_override

        def _build_step_info(
            status: str,
            session_id: Optional[str],
            assistant_text: str,
            log_path: Optional[Path],
        ) -> Dict[str, Any]:
            combined_perms = step_permissions + [
                {"source": "acp_request_permission", **p}
                for p in step_logger.record.get("permissions", [])
            ]
            return {
                "step_no": step_no,
                "agent": agent_role,
                "tur": tur,
                "started_at": started_at,
                "finished_at": utc_now_iso(),
                "status": status,
                "acp_session_id": session_id,
                "assistant_output": assistant_text,
                "tool_calls": step_logger.record.get("tool_calls", []),
                "permissions": combined_perms,
                "step_log_path": _rel_or_abs(log_path, cwd) if log_path else None,
            }

        try:
            res = client.run_session(prompt_text, session_mode=requested_mode)
        except Exception as exc:
            failed_status = "cancelled" if isinstance(exc, ChainCancelledError) else "failed"
            partial_output = step_logger.record.get("assistant_output") or "".join(client._assistant_chunks).strip()
            log_file = step_logger.json_path if step_logger.json_path.exists() else None
            step_info = _build_step_info(
                status=failed_status,
                session_id=step_logger.record.get("session_id"),
                assistant_text=partial_output,
                log_path=log_file,
            )
            step_info["error"] = str(exc)
            recorder.add_step(step_info)
            raise

        return _build_step_info(
            status=res.get("stop_reason", "completed"),
            session_id=res.get("session_id"),
            assistant_text=res.get("assistant_output", ""),
            log_path=Path(res["log_path"]) if res.get("log_path") else None,
        )

    seq = 1
    step_no = 0
    tur = 0
    pending_target = "ajan1"
    pending_red_path: Optional[Path] = None
    ajan1_out_path = recorder.run_dir / "tur_0_ajan1.json"
    ajan2_out_path = recorder.run_dir / "tur_0_ajan2.json"

    try:
        while True:
            if cancel_event is not None and cancel_event.is_set():
                raise ChainCancelledError("Kullanıcı işlemi iptal etti.")
            # ── 1. AJAN 1 ──────────────────────────────────────────────────────
            if pending_target == "ajan1":
                step_no += 1
                ajan1_out_path = recorder.run_dir / f"tur_{tur}_ajan1.json"
                a1_rel = _rel_or_abs(ajan1_out_path, cwd)

                if tur == 0 and initial_ajan1_override is not None:
                    override_src = initial_ajan1_override if initial_ajan1_override.is_absolute() else (cwd / initial_ajan1_override)
                    ajan1_out_path.write_text(override_src.read_text(encoding="utf-8"), encoding="utf-8")
                    step_info = {
                        "step_no": step_no,
                        "agent": "ajan1",
                        "tur": tur,
                        "started_at": utc_now_iso(),
                        "finished_at": utc_now_iso(),
                        "status": "fixture_input_loaded",
                        "acp_session_id": None,
                        "assistant_output": f"Başlangıç test girdisi yüklendi: {override_src.name}",
                        "tool_calls": [{
                            "timestamp": utc_now_iso(),
                            "tool": "initial-input",
                            "title": f"Başlangıç Ajan 1 girdisi yüklendi ({override_src.name})",
                            "exit_code": 0,
                        }],
                        "permissions": [],
                        "artifact_path": a1_rel,
                    }
                    recorder.add_step(step_info)
                else:
                    red_rel = _rel_or_abs(pending_red_path, cwd) if pending_red_path else None
                    prompt_a1 = _build_ajan1_prompt(
                        user_task=user_task,
                        source=source,
                        out_rel=a1_rel,
                        run_id=recorder.run_id,
                        seq=seq,
                        max_records=max_records,
                        red_rel=red_rel,
                        tur=tur,
                        max_tur=max_red_turu,
                    )
                    step_info = _run_acp_step(
                        step_no=step_no,
                        agent_role="ajan1",
                        tur=tur,
                        prompt_text=prompt_a1,
                        gate_cmd_desc=f"python src/ajan1_toplayici.py --source {source} --output {a1_rel}",
                    )
                    step_info["artifact_path"] = a1_rel
                    recorder.add_step(step_info)
                    if step_info["status"] == "rejected_by_user":
                        log_path = recorder.finalize("rejected_by_user", "Kullanıcı Ajan 1 iznini reddetti.")
                        notify("chain_end", status="rejected_by_user", reason="Kullanıcı Ajan 1 iznini reddetti.", log_path=str(log_path))
                        return recorder.record

                if not ajan1_out_path.exists():
                    reason = f"Ajan 1 çıktı dosyasını üretmedi: {a1_rel}"
                    log_path = recorder.finalize("failed", reason)
                    notify("chain_end", status="failed", reason=reason, log_path=str(log_path))
                    return recorder.record

                a1_data = json.loads(ajan1_out_path.read_text(encoding="utf-8"))
                a1_errs = validate_agent_message(a1_data)
                notify("validation", agent="ajan1", tur=tur, ok=(len(a1_errs) == 0), errors=a1_errs)
                if a1_errs and tur == 0 and initial_ajan1_override is None:
                    reason = "Ajan 1 çıktısı ortak mesaj sözleşmesine uymadı: " + "; ".join(a1_errs)
                    log_path = recorder.finalize("failed", reason)
                    notify("chain_end", status="failed", reason=reason, log_path=str(log_path))
                    return recorder.record

                seq = int((a1_data.get("envelope") or {}).get("seq", seq)) + 1
                recorder.record["ajan1_artifact_path"] = a1_rel
                pending_red_path = None
                recorder.add_transition("ajan1", "ajan2", "forward", tur, f"{a1_rel} -> Ajan 2")
                pending_target = "ajan2"

            # ── 2. AJAN 2 ──────────────────────────────────────────────────────
            if pending_target == "ajan2":
                step_no += 1
                a1_rel = _rel_or_abs(ajan1_out_path, cwd)
                ajan2_out_path = recorder.run_dir / f"tur_{tur}_ajan2.json"
                ajan2_red_path = recorder.run_dir / f"tur_{tur}_ajan2_red.json"
                a2_rel = _rel_or_abs(ajan2_out_path, cwd)
                a2_red_rel = _rel_or_abs(ajan2_red_path, cwd)
                a2_incoming_red_rel = _rel_or_abs(pending_red_path, cwd) if pending_red_path else None
                pending_red_path = None

                prompt_a2 = _build_ajan2_prompt(
                    user_task,
                    a1_rel,
                    a2_rel,
                    a2_red_rel,
                    incoming_red_rel=a2_incoming_red_rel,
                    source=source,
                    policeler_rel=effective_policeler_rel,
                    allow_subset=allow_subset,
                    tr61_v2=tr61_v2,
                    tr61_v3=tr61_v3,
                    referans_policeler_rel=effective_ref_rel,
                )
                subset_flag = " --allow-subset" if allow_subset else ""
                if tr61_v3 and source == "tr61-arsiv":
                    subset_flag += " --tr61-v3"
                    if effective_ref_rel:
                        subset_flag += f" --referans-policeler {effective_ref_rel}"
                elif tr61_v2 and source == "tr61-arsiv":
                    subset_flag += " --tr61-v2"
                a2_total_timeout = (
                    max(timeout_sec * 4, 1200) if allow_subset else max(timeout_sec * 6, 2400)
                ) if (tr61_v3 and source == "tr61-arsiv") else None
                a2_gate_desc = f"python src/ajan2_analiz.py --input {a1_rel} --policeler {effective_policeler_rel} --output {a2_rel} --red-output {a2_red_rel}{subset_flag}"
                if tr61_v3 and source == "tr61-arsiv":
                    a2_gate_desc += f" + ajan2_oneri.py --klasor {_rel_or_abs(recorder.run_dir / 'oneri', cwd)}"
                step_info = _run_acp_step(
                    step_no=step_no,
                    agent_role="ajan2",
                    tur=tur,
                    prompt_text=prompt_a2,
                    gate_cmd_desc=a2_gate_desc,
                    total_timeout_sec=a2_total_timeout,
                )
                step_info["artifact_path"] = a2_red_rel if ajan2_red_path.exists() else a2_rel
                recorder.add_step(step_info)
                if step_info["status"] == "rejected_by_user":
                    log_path = recorder.finalize("rejected_by_user", "Kullanıcı Ajan 2 iznini reddetti.")
                    notify("chain_end", status="rejected_by_user", reason="Kullanıcı Ajan 2 iznini reddetti.", log_path=str(log_path))
                    return recorder.record

                if ajan2_red_path.exists():
                    red_obj = json.loads(ajan2_red_path.read_text(encoding="utf-8"))
                    red_errs = validate_rejection_envelope(red_obj)
                    if red_errs:
                        reason = "Ajan 2 geçersiz red zarfı üretti: " + "; ".join(red_errs)
                        log_path = recorder.finalize("failed", reason, final_decision=red_obj)
                        notify("chain_end", status="failed", reason=reason, log_path=str(log_path))
                        return recorder.record

                    if tur >= max_red_turu:
                        reason = f"Geri gönderme üst sınırı ({max_red_turu} tur) aşıldı: {red_obj['gerekce']}"
                        recorder.record["total_red_turu"] = tur
                        log_path = recorder.finalize("max_retry_reached", reason, final_decision=red_obj)
                        notify("chain_end", status="max_retry_reached", reason=reason, decision=red_obj, log_path=str(log_path))
                        return recorder.record

                    tur += 1
                    recorder.record["total_red_turu"] = tur
                    hedef = red_obj.get("hedef_ajan", "ajan1")
                    pending_red_path = ajan2_red_path
                    pending_target = hedef
                    recorder.add_transition("ajan2", hedef, "red", tur, red_obj["gerekce"])
                    notify("retry", from_agent="ajan2", to_agent=hedef, tur=tur, max_tur=max_red_turu, decision=red_obj)
                    continue

                if not ajan2_out_path.exists():
                    reason = f"Ajan 2 ne çıktı ne de red zarfı üretti: {a2_rel}"
                    log_path = recorder.finalize("failed", reason)
                    notify("chain_end", status="failed", reason=reason, log_path=str(log_path))
                    return recorder.record

                a2_data = json.loads(ajan2_out_path.read_text(encoding="utf-8"))
                a2_errs = validate_agent_message(a2_data)
                if tr61_v3:
                    payload = a2_data.get("payload")
                    output = payload.get("output") if isinstance(payload, dict) else None
                    model = output.get("model") if isinstance(output, dict) else None
                    if model != "tr61-v3-taslak":
                        a2_errs.append("V3 seçildiğinde payload.output.model 'tr61-v3-taslak' olmalıdır.")
                    if isinstance(output, dict):
                        if not isinstance(output.get("katsayi_referansi"), dict):
                            a2_errs.append("V3 çıktısında payload.output.katsayi_referansi gerekli.")
                        if not isinstance(output.get("teminat_kararlari"), list):
                            a2_errs.append("V3 çıktısında payload.output.teminat_kararlari gerekli.")
                        if not isinstance(output.get("teminat_ozeti"), dict):
                            a2_errs.append("V3 çıktısında payload.output.teminat_ozeti gerekli.")
                        if "prim_toplama_kurali" in output:
                            a2_errs.append("V3 çıktısında prim_toplama_kurali bulunmamalıdır.")
                        for row in output.get("bolge_riskleri") or []:
                            if isinstance(row, dict) and any(str(k).endswith("_tl") for k in row):
                                a2_errs.append("V3 çıktısında TL prim alanı bulunmamalıdır.")
                                break
                elif tr61_v2:
                    payload = a2_data.get("payload")
                    output = payload.get("output") if isinstance(payload, dict) else None
                    model = output.get("model") if isinstance(output, dict) else None
                    if model != "tr61-v2-taslak":
                        a2_errs.append("V2 seçildiğinde payload.output.model 'tr61-v2-taslak' olmalıdır.")
                    elif output.get("prim_toplama_kurali") != "csv-sirali":
                        # Alanı olmayan mesajlar yalnızca eski kayıtların yeniden denetiminde kabul edilir.
                        a2_errs.append("Yeni V2 koşusunda payload.output.prim_toplama_kurali 'csv-sirali' olmalıdır.")
                notify("validation", agent="ajan2", tur=tur, ok=not a2_errs, errors=a2_errs)
                if (tr61_v2 or tr61_v3) and a2_errs:
                    model_tag = "V3" if tr61_v3 else "V2"
                    reason = f"Ajan 2 {model_tag} doğrulaması başarısız: " + "; ".join(a2_errs)
                    log_path = recorder.finalize("failed", reason)
                    notify("chain_end", status="failed", reason=reason, log_path=str(log_path))
                    return recorder.record
                seq = int((a2_data.get("envelope") or {}).get("seq", seq)) + 1
                recorder.record["ajan2_artifact_path"] = a2_rel
                recorder.add_transition("ajan2", "ajan3", "forward", tur, f"{a2_rel} -> Ajan 3")
                pending_target = "ajan3"

            # ── 3. AJAN 3 ──────────────────────────────────────────────────────
            if pending_target == "ajan3":
                step_no += 1
                a2_rel = _rel_or_abs(ajan2_out_path, cwd)
                ajan3_dec_path = recorder.run_dir / f"tur_{tur}_ajan3_karar.json"
                ajan3_rep_path = recorder.run_dir / f"tur_{tur}_nihai_rapor.md"
                a3_dec_rel = _rel_or_abs(ajan3_dec_path, cwd)
                a3_rep_rel = _rel_or_abs(ajan3_rep_path, cwd)

                a1_rel = _rel_or_abs(ajan1_out_path, cwd)
                police_arg = f" --policeler {effective_policeler_rel}" if (source == "tr61-arsiv" or policeler_path is not None) else ""
                if tr61_v3 and effective_ref_rel:
                    police_arg += f" --referans-policeler {effective_ref_rel}"
                prompt_a3 = _build_ajan3_prompt(user_task, a2_rel, a1_rel, a3_dec_rel, a3_rep_rel, police_arg)
                step_info = _run_acp_step(
                    step_no=step_no,
                    agent_role="ajan3",
                    tur=tur,
                    prompt_text=prompt_a3,
                    gate_cmd_desc=f"python src/ajan3_denetim.py --input {a2_rel} --ajan1-input {a1_rel}{police_arg} --decision {a3_dec_rel} --report {a3_rep_rel}",
                )
                step_info["artifact_path"] = a3_dec_rel
                recorder.add_step(step_info)
                if step_info["status"] == "rejected_by_user":
                    log_path = recorder.finalize("rejected_by_user", "Kullanıcı Ajan 3 iznini reddetti.")
                    notify("chain_end", status="rejected_by_user", reason="Kullanıcı Ajan 3 iznini reddetti.", log_path=str(log_path))
                    return recorder.record

                if not ajan3_dec_path.exists():
                    reason = f"Ajan 3 karar dosyasını üretmedi: {a3_dec_rel}"
                    log_path = recorder.finalize("failed", reason)
                    notify("chain_end", status="failed", reason=reason, log_path=str(log_path))
                    return recorder.record

                dec_obj = json.loads(ajan3_dec_path.read_text(encoding="utf-8"))
                dec_errs = validate_rejection_envelope(dec_obj)
                if dec_errs:
                    reason = "Ajan 3 geçersiz karar zarfı üretti: " + "; ".join(dec_errs)
                    log_path = recorder.finalize("failed", reason, final_decision=dec_obj)
                    notify("chain_end", status="failed", reason=reason, log_path=str(log_path))
                    return recorder.record

                if dec_obj["durum"] == "onay":
                    report_md = ajan3_rep_path.read_text(encoding="utf-8") if ajan3_rep_path.exists() else ""
                    log_path = recorder.finalize(
                        status="approved",
                        status_reason=dec_obj["gerekce"],
                        final_decision=dec_obj,
                        final_report_path=a3_rep_rel if ajan3_rep_path.exists() else None,
                        final_report_markdown=report_md,
                    )
                    notify(
                        "chain_end",
                        status="approved",
                        reason=dec_obj["gerekce"],
                        decision=dec_obj,
                        report_path=a3_rep_rel,
                        report_markdown=report_md,
                        log_path=str(log_path),
                    )
                    return recorder.record

                # duruma == "red"
                if tur >= max_red_turu:
                    reason = f"Geri gönderme üst sınırı ({max_red_turu} tur) aşıldı: {dec_obj['gerekce']}"
                    recorder.record["total_red_turu"] = tur
                    log_path = recorder.finalize("max_retry_reached", reason, final_decision=dec_obj)
                    notify("chain_end", status="max_retry_reached", reason=reason, decision=dec_obj, log_path=str(log_path))
                    return recorder.record

                tur += 1
                recorder.record["total_red_turu"] = tur
                hedef = dec_obj.get("hedef_ajan") or "ajan2"
                pending_red_path = ajan3_dec_path
                pending_target = hedef
                recorder.add_transition("ajan3", hedef, "red", tur, dec_obj["gerekce"])
                notify("retry", from_agent="ajan3", to_agent=hedef, tur=tur, max_tur=max_red_turu, decision=dec_obj)
                continue
    except ChainCancelledError as exc:
        reason = str(exc) or "Kullanıcı işlemi durdurdu (iptal)."
        log_path = recorder.finalize("cancelled", reason)
        notify("chain_end", status="cancelled", reason=reason, log_path=str(log_path))
        return recorder.record
    except Exception as exc:
        reason = f"Zincir çalıştırma hatası: {exc}"
        log_path = recorder.finalize("failed", reason)
        notify("chain_end", status="failed", reason=reason, log_path=str(log_path))
        raise


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="EMİN SİGORTA — Üç Ajanlı Zed ACP Zinciri ve Geri Gönderme Orkestratörü"
    )
    parser.add_argument("--config", default="config.json", help="Ayar dosyası yolu")
    parser.add_argument("--agent", default=None, help="config.json içindeki active_agent değerini geçersiz kılar")
    parser.add_argument(
        "--tr61-v2",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Eski TR61 V2 nüfus ve branş analizi (geriye dönük uyumluluk)",
    )
    parser.add_argument(
        "--tr61-v3",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="TR61 V3 göreli katsayı ve teminat önerisi akışı (verilmezse config.json chain.tr61_v3)",
    )
    parser.add_argument("--source", choices=("afad", "kandilli", "tr61-arsiv"), default=None, help="Ajan 1 web veri kaynağı")
    parser.add_argument("--policeler", default=None, help="Ajan 2 ve Ajan 3'e geçirilecek poliçe CSV dosyası")
    parser.add_argument(
        "--referans-policeler",
        default=None,
        help="TR61 V3: ilçe filtresi uygulanmış kullanıcı CSV'sinin süzülmemiş referans dosyası",
    )
    parser.add_argument("--allow-subset", action="store_true", help="TR61: yalnızca CSV kapsamındaki ilçeleri çalıştırır")
    parser.add_argument("--max-records", type=int, default=None, help="Ajan 1 en fazla kayıt sınırı")
    parser.add_argument("--gorev", default=DEFAULT_USER_TASK, help="Kullanıcı tarafından verilen tek iş")
    parser.add_argument("--max-tur", type=int, default=None, help="En fazla geri gönderme turu (0..2)")
    parser.add_argument("--initial-ajan1", default=None, help="İlk tur için opsiyonel Ajan 1 girdi JSON dosyası (red testi vb.)")
    parser.add_argument("--no-step-gate", action="store_true", help="Adım öncesi onay kapısını atlar (yalnızca ACP native izinleri sorulur)")
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)

    def cli_event(evt: Dict[str, Any]) -> None:
        t = evt["type"]
        if t == "chain_start":
            safe_print(f"\n=== EMİN SİGORTA — 3 Ajanlı Zed ACP Zinciri ({evt['agent_key']}) ===")
            safe_print(f"Oturum: {evt['session_slug']} | Üst red sınırı: {evt['max_red_turu']}")
            safe_print(f"Görev:  {evt['user_task']}\n")
        elif t == "step_start":
            safe_print(f"\n>>> [ADIM {evt['step_no']}] {evt['agent'].upper()} başlatılıyor (Tur {evt['tur']}/{evt['max_tur']})...")
        elif t == "stream":
            safe_print(evt["text"], end="", flush=True)
        elif t == "retry":
            safe_print(
                f"\n[GERİ GÖNDERME {evt['tur']}/{evt['max_tur']}] "
                f"{evt['from_agent']} -> {evt['to_agent']} | Gerekçe: {evt['decision']['gerekce']}"
            )
        elif t == "chain_end":
            safe_print(f"\n\n=== ZİNCİR SONLANDI: {evt['status']} ===")
            safe_print(f"Durum: {evt['reason']}")
            safe_print(f"Birleşik oturum kaydı: {evt['log_path']}")

    res = run_chain(
        config_path=Path(args.config),
        user_task=args.gorev,
        agent_override=args.agent,
        source_override=args.source,
        max_red_turu_override=args.max_tur,
        initial_ajan1_override=Path(args.initial_ajan1) if args.initial_ajan1 else None,
        event_callback=cli_event,
        require_step_permission=not args.no_step_gate,
        policeler_path=Path(args.policeler) if args.policeler else None,
        allow_subset=args.allow_subset,
        tr61_v2=args.tr61_v2,
        tr61_v3=args.tr61_v3,
        referans_policeler_path=Path(args.referans_policeler) if args.referans_policeler else None,
        max_records_override=args.max_records,
    )
    if res.get("final_report_markdown"):
        safe_print("\n--- NİHAİ YÖNETİCİ RAPORU ---")
        safe_print(res["final_report_markdown"])
    return 0 if res["status"] == "approved" else 1


if __name__ == "__main__":
    sys.exit(main())
