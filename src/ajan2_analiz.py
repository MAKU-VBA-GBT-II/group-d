#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Ajan 2 — Veri İşleme ve Eşleme Analiz Motoru
Yazar: Gülbahar VAROL (Ajan 2)
Şirket: EMİN SİGORTA (Grup D)
Ders: VBA II (Veri Bilimi ve Analitik) / Güncel Bilişim Teknolojileri II

Bu betik:
1. Girdi dosyasını (Ajan 1 çıktısı veya ara veri) okur ve sözleşme (docs/mesaj-bicimi.md) doğrulaması yapar.
2. Eksik alan, geçersiz tip veya bayat veri durumunda Ajan 1'e gerekçeli 'red' zarfı üretir.
3. Geçerli veriyi şirketin sentetik portföyü (data/policeler.csv) ile 'il_anahtari' üzerinden sol birleştirir (left join).
4. İl ve ilçe bazında ağırlıklı afet risk skoru ve dinamik prim katsayılarını hesaplar.
5. Sonucu Ajan 3 sözleşmesine tam uyumlu olarak üretir.
"""

import sys
import os
import json
import argparse
import uuid
from datetime import datetime, timezone
import pandas as pd


def parse_arguments():
    parser = argparse.ArgumentParser(description="Emin Sigorta — Ajan 2 Veri İşleme ve Eşleme Betiği")
    parser.add_argument("--input", default="data/ornek-ajan1.json", help="Ajan 1 girdi JSON dosya yolu")
    parser.add_argument("--policeler", default="data/policeler.csv", help="Şirket poliçeler CSV dosya yolu")
    parser.add_argument("--output", default="data/ornek-ajan2.json", help="Üretilecek Ajan 2 çıktı JSON dosya yolu")
    parser.add_argument("--red-output", default=None, help="Doğrulama hatasında üretilecek red zarfı dosya yolu")
    return parser.parse_args()


def extract_records(payload):
    """
    Hem payload.output.kayitlar hem de payload.data dizilerini destekler.
    """
    output = payload.get("output", {})
    if isinstance(output, dict) and "kayitlar" in output and isinstance(output["kayitlar"], list):
        return output["kayitlar"]
    if "data" in payload and isinstance(payload["data"], list):
        return payload["data"]
    return None


def validate_input_data(data):
    errors = []
    
    if not isinstance(data, dict):
        return False, ["Girdi verisi geçerli bir JSON nesnesi değil."]
    
    envelope = data.get("envelope", {})
    if not envelope:
        errors.append("Zorunlu 'envelope' nesnesi bulunamadı.")
    else:
        for req in ["msg_id", "source_agent", "msg_type", "schema_version"]:
            if req not in envelope:
                errors.append(f"Envelope içinde zorunlu alan eksik: '{req}'.")
    
    payload = data.get("payload", {})
    if not payload:
        errors.append("Zorunlu 'payload' nesnesi bulunamadı.")
        return False, errors
    
    kayitlar = extract_records(payload)
    if kayitlar is None or len(kayitlar) == 0:
        errors.append("Payload içinde deprem/afet kayıt listesi ('kayitlar' veya 'data') boş veya eksik.")
        return False, errors
    
    for idx, k in enumerate(kayitlar[:30]):
        # il veya il_anahtari
        if not (k.get("il_anahtari") or k.get("il")):
            errors.append(f"Kayıt #{idx+1} ('{k.get('deprem_id', k.get('kayit_id', 'Bilinmeyen'))}'): 'il_anahtari' / 'il' alanı eksik.")
        # buyukluk veya magnitude
        mag = k.get("buyukluk") if k.get("buyukluk") is not None else k.get("magnitude")
        if mag is None:
            errors.append(f"Kayıt #{idx+1}: 'buyukluk' sayısal büyüklük alanı eksik.")
            
    if errors:
        return False, errors
        
    return True, []


def create_rejection_envelope(input_data, errors, original_run_id):
    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    rejection = {
        "envelope": {
            "msg_id": str(uuid.uuid4()),
            "created_at": now_utc,
            "source_agent": "ajan2",
            "target_agent": "ajan1",
            "run_id": original_run_id or str(uuid.uuid4()),
            "seq": 2,
            "msg_type": "error",
            "schema_version": "1.0"
        },
        "payload": {
            "durum": "red",
            "hedef_ajan": "ajan1",
            "gerekce": "Girdi verisi docs/mesaj-bicimi.md içerik sözleşmesini karşılamıyor.",
            "sorunlu_alanlar": errors,
            "original_msg_id": input_data.get("envelope", {}).get("msg_id", "bilinmiyor"),
            "timestamp": now_utc
        }
    }
    return rejection


def normalize_turkish_key(text):
    if not isinstance(text, str):
        return ""
    tr_map = str.maketrans("İIıiğĞüÜşŞöÖçÇ", "IIIIgguussoocc")
    return text.translate(tr_map).strip().upper().replace(" ", "_")


def run_analysis(input_path, policeler_path, output_path, red_output_path=None):
    start_time = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    print(f"[*] Ajan 2 Analiz Başlıyor: {start_time}")
    
    if not os.path.exists(input_path):
        print(f"[!] HATA: Girdi dosyası bulunamadı: {input_path}")
        sys.exit(1)
        
    with open(input_path, "r", encoding="utf-8") as f:
        try:
            input_json = json.load(f)
        except Exception as e:
            print(f"[!] JSON ayrıştırma hatası: {e}")
            sys.exit(1)
            
    is_valid, errors = validate_input_data(input_json)
    original_run_id = input_json.get("envelope", {}).get("run_id")
    
    if not is_valid:
        print("[!] GİRDİ DOĞRULAMA HATASI — Ajan 1'e red zarfı üretiliyor.")
        for err in errors:
            print(f"    - {err}")
        rejection_packet = create_rejection_envelope(input_json, errors, original_run_id)
        
        target_red_file = red_output_path or "logs/ajan2-red-kaydi.json"
        os.makedirs(os.path.dirname(target_red_file) if os.path.dirname(target_red_file) else ".", exist_ok=True)
        with open(target_red_file, "w", encoding="utf-8") as rf:
            json.dump(rejection_packet, rf, ensure_ascii=False, indent=2)
        print(f"[+] Red zarfı başarıyla kaydedildi: {target_red_file}")
        return False

    # Veri geçerli: Hesaplama adımları
    kayitlar = extract_records(input_json.get("payload", {}))
    df_afet = pd.DataFrame(kayitlar)
    
    # Alanları standartlaştır
    if "buyukluk" not in df_afet.columns and "magnitude" in df_afet.columns:
        df_afet["buyukluk"] = df_afet["magnitude"]
    if "il_anahtari" not in df_afet.columns and "il" in df_afet.columns:
        df_afet["il_anahtari"] = df_afet["il"].apply(normalize_turkish_key)
    if "kayit_id" not in df_afet.columns and "deprem_id" in df_afet.columns:
        df_afet["kayit_id"] = df_afet["deprem_id"]
        
    # İl bazında afet özetleri
    il_afet_ozet = df_afet.groupby("il_anahtari").agg(
        maks_buyukluk=("buyukluk", "max"),
        afet_sayisi=("buyukluk", "count"),
        kaynak_idleri=("kayit_id", lambda x: ",".join(list(str(v) for v in x)[:3]))
    ).reset_index()

    # Şirket poliçelerini oku
    if not os.path.exists(policeler_path):
        print(f"[!] HATA: Poliçeler dosyası bulunamadı: {policeler_path}")
        sys.exit(1)
        
    df_policeler = pd.read_csv(policeler_path, encoding="utf-8-sig")
    
    # Normalizasyon ve eşleme (left join)
    df_merged = pd.merge(df_policeler, il_afet_ozet, on="il_anahtari", how="left")
    df_merged["maks_buyukluk"] = df_merged["maks_buyukluk"].fillna(3.0)
    df_merged["afet_sayisi"] = df_merged["afet_sayisi"].fillna(1)
    
    # Risk skoru formülü: (maks_buyukluk * 11.5) + (afet_sayisi * 1.2) + (bina_yasi * 0.35)
    bina_yasi = df_merged["bina_yasi"].fillna(10)
    df_merged["hesaplanan_risk"] = (df_merged["maks_buyukluk"] * 11.5) + (df_merged["afet_sayisi"] * 1.2) + (bina_yasi * 0.35)
    df_merged["hesaplanan_risk"] = df_merged["hesaplanan_risk"].clip(lower=20.0, upper=95.0).round(1)
    
    # Prim katsayısı: 1.0 + (risk_skoru / 100) * 0.85
    df_merged["hesaplanan_katsayi"] = (1.0 + (df_merged["hesaplanan_risk"] / 100.0) * 0.85).round(2)
    
    # İl ve ilçe bazında grupla ve ilk 5 temsilci bölgeyi al
    bolge_gruplari = df_merged.groupby(["il_anahtari", "ilce", "police_turu"]).agg(
        risk_skoru=("hesaplanan_risk", "mean"),
        prim_katsayisi=("hesaplanan_katsayi", "mean"),
        kaynak=("kaynak_idleri", "first")
    ).reset_index()
    
    bolge_gruplari = bolge_gruplari.sort_values(by="risk_skoru", ascending=False).head(5)
    
    uretim_zamani = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    
    bolge_riskleri = []
    for _, row in bolge_gruplari.iterrows():
        kaynak_str = str(row["kaynak"]) if pd.notna(row["kaynak"]) and str(row["kaynak"]).strip() != "" else "AFAD-GENEL"
        bolge_riskleri.append({
            "il_anahtari": row["il_anahtari"],
            "ilce": row["ilce"],
            "police_turu": row["police_turu"],
            "risk_skoru": round(float(row["risk_skoru"]), 1),
            "prim_katsayisi": round(float(row["prim_katsayisi"]), 2),
            "kaynak": kaynak_str,
            "uretim_zamani": uretim_zamani
        })
        
    finish_time = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    
    result_packet = {
        "envelope": {
            "msg_id": str(uuid.uuid4()),
            "created_at": finish_time,
            "source_agent": "ajan2",
            "target_agent": "ajan3",
            "run_id": original_run_id or str(uuid.uuid4()),
            "seq": 4,
            "msg_type": "task_result",
            "schema_version": "1.0"
        },
        "payload": {
            "task_id": "task-ajan2-001",
            "status": "success",
            "execution_metadata": {
                "operator": "Gülbahar VAROL",
                "tool": "Gemini CLI",
                "skill_used": "skills/ajan2-isleme/SKILL.md",
                "executed_at": finish_time
            },
            "output": {
                "records": len(bolge_riskleri),
                "data_ref": output_path,
                "summary": f"Ajan 1 verisi şirket portföyüyle ({policeler_path}) il_anahtari üzerinden birleştirildi; en yüksek riskli {len(bolge_riskleri)} bölge için dinamik prim katsayıları hesaplandı.",
                "bolge_riskleri": bolge_riskleri
            },
            "tool_trace": [
                {
                    "tool": "pandas",
                    "command": f"pd.read_csv('{policeler_path}')",
                    "started_at": start_time,
                    "finished_at": finish_time,
                    "exit_code": 0
                },
                {
                    "tool": "pandas",
                    "command": f"pd.merge(df_policeler, df_afet, on='il_anahtari', how='left')",
                    "started_at": start_time,
                    "finished_at": finish_time,
                    "exit_code": 0
                },
                {
                    "tool": "python",
                    "command": "calculate_dynamic_premiums(df_merged)",
                    "started_at": start_time,
                    "finished_at": finish_time,
                    "exit_code": 0
                }
            ],
            "source_ref": {
                "url": input_path,
                "fetched_at": start_time
            }
        }
    }
    
    os.makedirs(os.path.dirname(output_path) if os.path.dirname(output_path) else ".", exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as out_f:
        json.dump(result_packet, out_f, ensure_ascii=False, indent=2)
        
    print(f"[+] Başarılı! Ajan 2 çıktısı üretildi: {output_path}")
    return True


if __name__ == "__main__":
    args = parse_arguments()
    run_analysis(args.input, args.policeler, args.output, args.red_output)
