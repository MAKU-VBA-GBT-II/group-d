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
from pathlib import Path
import json
import argparse
import uuid
from datetime import datetime, timezone, timedelta
import pandas as pd
import csv
import math
if __package__:
    from .ajan2_tr61 import district_scores, PolicyValidationError
    from .ajan2_tr61_v2 import district_scores_v2, DEFAULT_POPULATION, PREMIUM_RULE
    from .ajan2_tr61_v3 import DEFAULT_PORTFOLIO, analyze_v3, read_policies
    from .simulasyon import police_uret, csv_yaz
else:
    from ajan2_tr61 import district_scores, PolicyValidationError
    from ajan2_tr61_v2 import district_scores_v2, DEFAULT_POPULATION, PREMIUM_RULE
    from ajan2_tr61_v3 import DEFAULT_PORTFOLIO, analyze_v3, read_policies
    from simulasyon import police_uret, csv_yaz


def parse_arguments():
    parser = argparse.ArgumentParser(description="Emin Sigorta — Ajan 2 Veri İşleme ve Eşleme Betiği")
    parser.add_argument("--input", default="data/ornek-ajan1.json", help="Ajan 1 girdi JSON dosya yolu")
    parser.add_argument("--policeler", default=None, help="Şirket poliçeler CSV dosya yolu (TR61 için ayrı portföy)")
    parser.add_argument("--output", default="data/ornek-ajan2.json", help="Üretilecek Ajan 2 çıktı JSON dosya yolu")
    parser.add_argument("--red-output", default=None, help="Doğrulama hatasında üretilecek red zarfı dosya yolu")
    parser.add_argument("--allow-subset", action="store_true", help="TR61: yalnızca CSV kapsamındaki ilçeleri analiz et")
    model = parser.add_mutually_exclusive_group()
    model.add_argument('--tr61-v2', action='store_true', help='Opt-in TR61 v2 model')
    model.add_argument('--tr61-v3', action='store_true', help='TR61 v3: TL fiyatı yok, 43 ilçe ortalaması 1 olan katsayı')
    parser.add_argument('--referans-policeler', default=None,
                        help='TR61 v3: ilçe filtresi uygulanmış kullanıcı CSV\'sinin süzülmemiş hali')
    args = parser.parse_args()
    if args.referans_policeler and not args.tr61_v3:
        parser.error('--referans-policeler yalnızca --tr61-v3 ile kullanılır')
    return args


def extract_records(payload):
    output = payload.get("output", {})
    if isinstance(output, dict) and "kayitlar" in output:
        return output["kayitlar"]
    return payload.get("data")


def normalize_records(payload):
    records = extract_records(payload)
    if not isinstance(records, list):
        return records
    legacy = "kayitlar" not in payload.get("output", {})
    result = []
    for record in records:
        if not isinstance(record, dict):
            result.append(record)
            continue
        row = dict(record)
        if "tarih_saat" in row and "olay_zamani" not in row:
            row["olay_zamani"] = row["tarih_saat"]
        if legacy:
            for old, new in (("deprem_id", "kayit_id"), ("tarih_saat", "olay_zamani")):
                if new not in row and old in row:
                    row[new] = row[old]
            if isinstance(row.get("kaynak"), str):
                row["kaynak"] = row["kaynak"].lower()
        result.append(row)
    return result


def parse_utc(value):
    if not isinstance(value, str) or not value.endswith("Z") or "T" not in value:
        raise ValueError("ISO 8601 UTC gerekli")
    return datetime.fromisoformat(value[:-1] + "+00:00")


def validate_input_data(data, now=None):
    now = now or datetime.now(timezone.utc)
    errors = []
    def fail(path, reason):
        errors.append(f"{path}: {reason}")
    def timestamp(value, path, fresh=False):
        try:
            dt = parse_utc(value)
            if fresh and (now - dt).total_seconds() > 14 * 86400:
                fail(path, "14 günden eski")
            if dt > now:
                fail(path, "gelecek tarih")
        except (ValueError, TypeError):
            fail(path, "geçersiz ISO 8601 UTC")
    def uuid4(value, path):
        try:
            if uuid.UUID(str(value)).version != 4:
                raise ValueError()
        except (ValueError, TypeError):
            fail(path, "UUID4 gerekli")
    if not isinstance(data, dict):
        return False, ["girdi: JSON nesnesi gerekli"]
    env = data.get("envelope")
    if not isinstance(env, dict):
        return False, ["envelope: nesne gerekli"]
    for field in ("msg_id", "run_id"):
        uuid4(env.get(field), "envelope." + field)
    timestamp(env.get("created_at"), "envelope.created_at")
    for field, allowed in {"source_agent": ("ajan1",), "target_agent": ("ajan2", "cekirdek"), "msg_type": ("task_result",), "schema_version": ("1.0",)}.items():
        if env.get(field) not in allowed:
            fail("envelope." + field, "geçersiz değer")
    if type(env.get("seq")) is not int or env["seq"] < 1:
        fail("envelope.seq", "pozitif tamsayı gerekli")
    payload = data.get("payload")
    if not isinstance(payload, dict):
        return False, errors + ["payload: nesne gerekli"]
    if not isinstance(payload.get("task_id"), str) or not payload["task_id"].strip():
        fail("payload.task_id", "zorunlu metin")
    if payload.get("status") not in ("success", "partial"):
        fail("payload.status", "success veya partial gerekli")
    source = payload.get("source_ref")
    if not isinstance(source, dict):
        fail("payload.source_ref", "nesne gerekli")
    else:
        if not isinstance(source.get("url"), str) or not source["url"].strip():
            fail("payload.source_ref.url", "zorunlu metin")
        timestamp(source.get("fetched_at"), "payload.source_ref.fetched_at", True)
    trace = payload.get("tool_trace")
    if not isinstance(trace, list) or not trace:
        fail("payload.tool_trace", "boş olmayan dizi gerekli")
    else:
        for i, entry in enumerate(trace):
            p = f"payload.tool_trace[{i}]"
            if not isinstance(entry, dict):
                fail(p, "nesne gerekli")
                continue
            for field in ("tool", "command"):
                if not isinstance(entry.get(field), str) or not entry[field].strip():
                    fail(p + "." + field, "zorunlu metin")
            for field in ("started_at", "finished_at"):
                timestamp(entry.get(field), p + "." + field)
            if type(entry.get("exit_code")) is not int:
                fail(p + ".exit_code", "tamsayı gerekli")
    output = payload.get("output")
    if not isinstance(output, dict):
        return False, errors + ["payload.output: nesne gerekli"]
    historical = isinstance(output.get("bolge"), dict) and output["bolge"].get("kod") == "TR61"
    if historical:
        hazards = output.get("ilce_tehlike_ozeti")
        if not isinstance(hazards, list) or len(hazards) != 43:
            fail("payload.output.ilce_tehlike_ozeti", "43 ilçe gerekli")
        else:
            for i, hazard in enumerate(hazards):
                timestamp(hazard.get("uretim_zamani") if isinstance(hazard, dict) else None,
                          f"payload.output.ilce_tehlike_ozeti[{i}].uretim_zamani", True)
        sources = output.get("tehlike_kaynaklari")
        if not isinstance(sources, list) or not sources:
            fail("payload.output.tehlike_kaynaklari", "kaynaklar gerekli")
        else:
            for i, source in enumerate(sources):
                if not isinstance(source, dict) or not source.get("url"):
                    fail(f"payload.output.tehlike_kaynaklari[{i}]", "kaynak URL gerekli")
                else:
                    timestamp(source.get("fetched_at"), f"payload.output.tehlike_kaynaklari[{i}].fetched_at", True)
    records = normalize_records(payload)
    canonical = "kayitlar" in output
    base = "payload.output.kayitlar" if canonical else "payload.data"
    if not isinstance(records, list) or not records:
        return False, errors + [base + ": boş olmayan dizi gerekli"]
    count_field = "kayit_sayisi" if canonical else "records"
    if type(output.get(count_field)) is not int or output[count_field] != len(records):
        fail("payload.output." + count_field, "kayıt sayısı dizi uzunluğuyla eşleşmeli")
    seen = set()
    for i, row in enumerate(records):
        p = f"{base}[{i}]"
        if not isinstance(row, dict):
            fail(p, "nesne gerekli")
            continue
        modern = "konum" in row or "eksik_alanlar" in row
        nullable = {"enlem", "boylam", "derinlik_km", "il", "ilce", "il_anahtari"}
        missing = row.get("eksik_alanlar", [])
        if modern:
            if not isinstance(row.get("konum"), str) or not row["konum"].strip():
                fail(p + ".konum", "zorunlu metin")
            if not isinstance(missing, list) or any(not isinstance(v, str) for v in missing):
                fail(p + ".eksik_alanlar", "metin dizisi gerekli")
                missing = []
            for field in nullable:
                if row.get(field) is None and field not in missing and not (field == "il_anahtari" and row.get("il") is None):
                    fail(p + "." + field, "eksik alan bildirilmemiş")
                if row.get(field) is not None and field in missing:
                    fail(p + "." + field, "eksik alan bildirimiyle çelişiyor")
        for field in ("kayit_id", "il", "ilce", "il_anahtari", "kaynak"):
            if modern and field in nullable and row.get(field) is None:
                continue
            if not isinstance(row.get(field), str) or not row[field].strip():
                fail(p + "." + field, "zorunlu metin")
        if isinstance(row.get("kayit_id"), str):
            if row["kayit_id"] in seen:
                fail(p + ".kayit_id", "tekrarlanan kimlik")
            seen.add(row["kayit_id"])
        if not modern and row.get("kaynak") not in ("afad", "kandilli", "mgm"):
            fail(p + ".kaynak", "geçersiz kaynak")
        if row.get("il") is not None and row.get("il_anahtari") is not None and row.get("il_anahtari") != normalize_turkish_key(row.get("il")):
            fail(p + ".il_anahtari", "il ile uyumsuz")
        for field, low, high in (("enlem", -90, 90), ("boylam", -180, 180), ("derinlik_km", 0, 1000), ("buyukluk", -10, 10)):
            value = row.get(field)
            if modern and field in nullable and value is None:
                continue
            if type(value) not in (int, float) or not low <= value <= high:
                fail(p + "." + field, "geçersiz sayısal değer")
        timestamp(row.get("olay_zamani"), p + ".olay_zamani")
        timestamp(row.get("uretim_zamani"), p + ".uretim_zamani", True)
    return not errors, errors


def create_rejection_envelope(input_data, errors, original_run_id):
    return {
        "durum": "red",
        "hedef_ajan": "ajan1",
        "gerekce": "; ".join(errors),
        "sorunlu_alanlar": list(dict.fromkeys(e.split(": ", 1)[0] for e in errors))
    }


def normalize_turkish_key(text):
    if not isinstance(text, str):
        return ""
    tr_map = str.maketrans("İIıiğĞüÜşŞöÖçÇ", "IIIIgguussoocc")
    return text.translate(tr_map).strip().upper().replace(" ", "_").replace("-", "_")


def eligible_for_turkey(row):
    # Conservative filter: no inferred geography, no foreign GeoNet records.
    if str(row.get("kaynak", "")).strip().lower() == "geonet":
        return False
    if not all(isinstance(row.get(k), str) and row[k].strip() for k in ("il", "ilce", "il_anahtari")):
        return False
    lat, lon = row.get("enlem"), row.get("boylam")
    return type(lat) in (int, float) and type(lon) in (int, float) and 35.8 <= lat <= 42.2 and 25.5 <= lon <= 45.0



def portable_path(value):
    path = Path(value)
    try:
        return path.resolve().relative_to(
            Path(__file__).resolve().parent.parent
        ).as_posix()
    except ValueError:
        return "<external-path>/" + path.name


def run_analysis(input_path, policeler_path, output_path, red_output_path=None, *, allow_subset=False, tr61_v2=False,
                 tr61_v3=False, reference_path=None):
    start_time = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    print(f"[*] Ajan 2 Analiz Başlıyor: {start_time}")
    
    if not Path(input_path).exists():
        print(f"[!] HATA: Girdi dosyası bulunamadı: {input_path}")
        sys.exit(1)
        
    with Path(input_path).open("r", encoding="utf-8") as f:
        try:
            input_json = json.load(f)
        except Exception as e:
            print(f"[!] JSON ayrıştırma hatası: {e}")
            sys.exit(1)
            
    is_valid, errors = validate_input_data(input_json)
    original_run_id = (input_json.get("envelope") or {}).get("run_id") if isinstance(input_json, dict) and isinstance(input_json.get("envelope"), dict) else None
    
    if not is_valid:
        print("[!] GİRDİ DOĞRULAMA HATASI — Ajan 1'e red zarfı üretiliyor.")
        for err in errors:
            print(f"    - {err}")
        rejection_packet = create_rejection_envelope(input_json, errors, original_run_id)
        
        target_red_file = red_output_path or "logs/ajan2-red-kaydi.json"
        Path(target_red_file).parent.mkdir(parents=True, exist_ok=True)
        with Path(target_red_file).open("w", encoding="utf-8") as rf:
            json.dump(rejection_packet, rf, ensure_ascii=False, indent=2)
        print(f"[+] Red zarfı başarıyla kaydedildi: {target_red_file}")
        return False

    if input_json["payload"].get("output", {}).get("bolge", {}).get("kod") == "TR61":
        if policeler_path is None:
            policeler_path = str(Path(output_path).parent / "policeler-tr61.csv")
            csv_yaz(police_uret(tr61=True), policeler_path)
        return run_tr61(input_json, input_path, policeler_path, output_path, red_output_path, start_time, allow_subset=allow_subset,
                        tr61_v2=tr61_v2, tr61_v3=tr61_v3, reference_path=reference_path)

    policeler_path = policeler_path or "data/policeler.csv"
    # Veri geçerli: Hesaplama adımları
    kayitlar = normalize_records(input_json["payload"])
    eligible = [r for r in kayitlar if eligible_for_turkey(r)]
    excluded = len(kayitlar) - len(eligible)
    print(f"[*] Coğrafi filtre: {len(eligible)} uygun, {excluded} hariç")
    df_afet = pd.DataFrame(eligible, columns=["il_anahtari", "ilce", "buyukluk", "kayit_id"])
    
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
        kaynak_idleri=("kayit_id", lambda x: ",".join(sorted(set(str(v) for v in x))))
    ).reset_index()

    # Şirket poliçelerini oku
    if not Path(policeler_path).exists():
        print(f"[!] HATA: Poliçeler dosyası bulunamadı: {policeler_path}")
        sys.exit(1)
        
    df_policeler = pd.read_csv(policeler_path, encoding="utf-8-sig")
    
    # Normalizasyon ve eşleme (left join)
    df_merged = pd.merge(df_policeler, il_afet_ozet, on="il_anahtari", how="left")
    df_merged = df_merged[df_merged["kaynak_idleri"].notna()].copy()
    if df_merged.empty:
        print("[*] Uygun eşleşme yok; boş risk listesi üretilecek.")
    
    # Risk skoru formülü: (maks_buyukluk * 11.5) + (afet_sayisi * 1.2) + (bina_yasi * 0.35)
    bina_yasi = pd.to_numeric(df_merged["bina_yasi"], errors="coerce").fillna(10.0)
    maks_buyukluk = pd.to_numeric(df_merged["maks_buyukluk"], errors="coerce")
    afet_sayisi = pd.to_numeric(df_merged["afet_sayisi"], errors="coerce")
    df_merged["hesaplanan_risk"] = (
        (maks_buyukluk * 11.5) + (afet_sayisi * 1.2) + (bina_yasi * 0.35)
    ).astype(float).clip(lower=20.0, upper=95.0).round(1)

    # Prim katsayısı: 1.0 + (risk_skoru / 100) * 0.85
    df_merged["hesaplanan_katsayi"] = (1.0 + (df_merged["hesaplanan_risk"] / 100.0) * 0.85).astype(float).round(2)
    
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
        kaynak_str = str(row["kaynak"]) if pd.notna(row["kaynak"]) and str(row["kaynak"]).strip() != "" else ""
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
            "seq": input_json["envelope"]["seq"] + 1,
            "msg_type": "task_result",
            "schema_version": "1.0"
        },
        "payload": {
            "task_id": str(uuid.uuid4()),
            "status": "success" if bolge_riskleri else "partial",
            "execution_metadata": {
                "operator": "Gülbahar VAROL",
                "tool": "Python / pandas",
                "skill_used": "skills/ajan2-isleme/SKILL.md",
                "executed_at": finish_time
            },
            "output": {
                "records": len(bolge_riskleri),
                "data_ref": portable_path(output_path),
                "summary": f"Ajan 1 verisi şirket portföyüyle ({portable_path(policeler_path)}) il_anahtari üzerinden birleştirildi; en yüksek riskli {len(bolge_riskleri)} bölge için dinamik prim katsayıları hesaplandı. Coğrafi filtre: {excluded} kayıt hariç; uygun eşleşme yoksa risk üretilmedi.",
                "bolge_riskleri": bolge_riskleri
            },
            "tool_trace": [
                {
                    "tool": "pandas",
                    "command": f"pd.read_csv('{portable_path(policeler_path)}')",
                    "started_at": start_time,
                    "finished_at": finish_time,
                    "exit_code": 0
                },
                {
                    "tool": "pandas",
                    "command": f"pd.merge(df_policeler, il_afet_ozet, on='il_anahtari', how='left')",
                    "started_at": start_time,
                    "finished_at": finish_time,
                    "exit_code": 0
                },
                {
                    "tool": "python",
                    "command": "run_analysis: risk skoru ve prim katsayısı hesabı",
                    "started_at": start_time,
                    "finished_at": finish_time,
                    "exit_code": 0
                }
            ],
            "source_ref": {
                "url": portable_path(input_path),
                "fetched_at": start_time
            }
        }
    }
    
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    with Path(output_path).open("w", encoding="utf-8") as out_f:
        json.dump(result_packet, out_f, ensure_ascii=False, indent=2)
        
    print(f"[+] Başarılı! Ajan 2 çıktısı üretildi: {output_path}")
    return True


def run_tr61(data, input_path, policeler_path, output_path, red_output_path, start_time, *, allow_subset=False, tr61_v2=False,
             tr61_v3=False, reference_path=None):
    output = data["payload"]["output"]
    try:
        if tr61_v3:
            policies = read_policies(policeler_path)
        else:
            try:
                with Path(policeler_path).open(encoding="utf-8-sig", newline="") as f:
                    reader = csv.DictReader(f, strict=True)
                    required = {"police_id", "il", "ilce", "il_anahtari", "police_turu", "bina_yasi", "prim_tutari"}
                    if not required.issubset(reader.fieldnames or []) or len(set(reader.fieldnames or [])) != len(reader.fieldnames or []):
                        raise PolicyValidationError("CSV başlıkları eksik veya mükerrer")
                    policies = list(reader)
                    if any(None in row or any(v is None for v in row.values()) for row in policies):
                        raise PolicyValidationError("CSV satır uzunluğu geçersiz")
            except (OSError, UnicodeError, csv.Error) as exc:
                raise PolicyValidationError("Poliçe CSV okunamadı") from exc
        hazards = output["ilce_tehlike_ozeti"]
        if tr61_v3:
            command = "analyze_v3"
            uploaded = read_policies(reference_path) if reference_path else None
            scores, reference, decisions, summary = analyze_v3(
                hazards, policies, allow_subset=allow_subset, reference_policies=uploaded)
            extra = {"nufus_data_ref": portable_path(DEFAULT_POPULATION),
                     "teminat_kararlari": decisions, "teminat_ozeti": summary,
                     "oneri_durumu": {"durum": "bekliyor"},
                     "katsayi_referansi": {**reference,
                                           "yuklenen_data_ref": portable_path(reference_path) if reference_path else None,
                                           "varsayilan_data_ref": portable_path(DEFAULT_PORTFOLIO)}}
        elif tr61_v2:
            command = "district_scores_v2"
            scores = district_scores_v2(hazards, policies, allow_subset=allow_subset)
            extra = {"nufus_data_ref": portable_path(DEFAULT_POPULATION), "prim_toplama_kurali": PREMIUM_RULE}
        else:
            command, extra = "district_scores", {}
            scores = district_scores(hazards, policies, allow_subset=allow_subset)
        ids = {}
        raw_groups = {}
        for row in output["kayitlar"]:
            if row.get("resmi_ilce_eslesti") is not True:
                continue
            key = (row.get("il_anahtari"), row.get("ilce_anahtari"))
            ids.setdefault(key, []).append(row["kayit_id"])
            raw_groups.setdefault(key, []).append(row)
        for hazard in hazards:
            key = (hazard["il_anahtari"], hazard["ilce_anahtari"])
            if len(ids.get(key, [])) != hazard["deprem_sayisi"]:
                raise ValueError(f"TR61 ham arşiv / ilçe özeti kayıt sayısı uyuşmuyor: {key}")
            group = raw_groups.get(key, [])
            mags = [float(r["buyukluk"]) for r in group if isinstance(r.get("buyukluk"), (int, float))]
            depths = [float(r["derinlik_km"]) for r in group if isinstance(r.get("derinlik_km"), (int, float))]
            energy = sum(10 ** (1.5 * m + 4.8) for m in mags)
            cutoff = datetime.fromisoformat(hazard["uretim_zamani"].replace("Z", "+00:00")) - timedelta(days=3652)
            dates = [datetime.fromisoformat(r["olay_zamani"].replace("Z", "+00:00")) for r in group]
            recent = sum(dt >= cutoff for dt in dates)
            expected = {
                "son_10_yil_deprem_sayisi": recent,
                "m3_ustu_sayisi": sum(m >= 3 for m in mags),
                "m4_ustu_sayisi": sum(m >= 4 for m in mags),
                "m5_ustu_sayisi": sum(m >= 5 for m in mags),
                "maks_buyukluk": round(max(mags), 2) if mags else 0,
                "ort_buyukluk": round(sum(mags) / len(mags), 2) if mags else 0,
                "ort_derinlik_km": round(sum(depths) / len(depths), 2) if depths else 0,
                "toplam_sismik_enerji_log10": round(math.log10(energy), 3) if energy else 0,
            }
            for field, value in expected.items():
                if not math.isclose(float(hazard[field]), value, rel_tol=0, abs_tol=1e-8):
                    raise ValueError(f"TR61 ham arşiv / ilçe özeti uyuşmuyor: {key} {field}")
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        for row in scores:
            key = (row["il_anahtari"], row["ilce_anahtari"])
            row["kaynak"] = ",".join(sorted(ids.get(key, [])))
            row["uretim_zamani"] = now
            row["police_turu"] = "Karma"
        packet = {
            "envelope": {"msg_id": str(uuid.uuid4()), "created_at": now,
                         "source_agent": "ajan2", "target_agent": "ajan3",
                         "run_id": data["envelope"]["run_id"], "seq": data["envelope"]["seq"] + 1,
                         "msg_type": "task_result", "schema_version": "1.0"},
            "payload": {"task_id": data["payload"]["task_id"], "status": "success",
                        "output": {"records": len(scores), "data_ref": portable_path(output_path),
                                   "summary": f"TR61: {len(scores)} ilçe, eğitim amaçlı risk endeksi",
                                   "kapsam": "csv-ilceleri" if allow_subset else "tam-tr61",
                                   "bolge_riskleri": scores, "model": scores[0]["model"],
                                   **extra,
                                   "police_data_ref": portable_path(policeler_path),
                                   "tehlike_kaynaklari": output["tehlike_kaynaklari"]},
                        "source_ref": {"url": portable_path(input_path), "fetched_at": start_time},
                        "tool_trace": [{"tool": "python", "command": command,
                                        "started_at": start_time, "finished_at": now, "exit_code": 0}]}}
        Path(output_path).parent.mkdir(parents=True, exist_ok=True)
        Path(output_path).write_text(json.dumps(packet, ensure_ascii=False, indent=2), encoding="utf-8")
        return True
    except (ValueError, TypeError, KeyError, OSError, csv.Error) as exc:
        target = Path(red_output_path or "logs/ajan2-red-kaydi.json")
        target.parent.mkdir(parents=True, exist_ok=True)
        policy_error = isinstance(exc, PolicyValidationError)
        rejection = create_rejection_envelope(data, [("policeler: " if policy_error else "TR61: ") + str(exc)], data["envelope"]["run_id"])
        if policy_error:
            rejection["hedef_ajan"] = "ajan2"
        target.write_text(json.dumps(rejection, ensure_ascii=False, indent=2), encoding="utf-8")
        return False


if __name__ == "__main__":
    args = parse_arguments()
    sys.exit(0 if run_analysis(args.input, args.policeler, args.output, args.red_output, allow_subset=args.allow_subset, tr61_v2=args.tr61_v2,
                                tr61_v3=args.tr61_v3, reference_path=args.referans_policeler) else 1)
