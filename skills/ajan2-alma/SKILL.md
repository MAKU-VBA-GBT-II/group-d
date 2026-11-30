---
name: ajan2-alma
description: Ajan 1 çıktısını veya ara veriyi teslim alma, girdi doğrulama ve eksik/hatalı veride red zarfı üretme kural seti.
version: 1.0
---

# Ajan 2: Veri Alma ve Doğrulama Becerisi (Skill)

**Sorumlu:** Gülbahar VAROL (Ajan 2 — Veri İşleme ve Eşleme)  
**Araç / Çalışma Ortamı:** Google Gemini CLI (`gemini --acp`) / ACP Uyumlu Çalışma  

## Amaç
Bu beceri, Ajan 1'den (Web Veri Toplayıcı) veya ara dosya deposundan gelen afet risk verilerinin `docs/mesaj-bicimi.md` İçerik Sözleşmesi'ne uygunluğunu denetler.

## Doğrulama Kuralları
1. **Zarf Denetimi (Envelope):**
   * `msg_id` UUID formatında olmalıdır.
   * `source_agent` 'ajan1' ve `target_agent` 'ajan2' (veya 'cekirdek') olmalıdır.
   * `schema_version` "1.0" ile uyuşmalıdır.
2. **Yük Denetimi (Payload):**
   * `payload.output.kayitlar` dizisi boş olmamalıdır.
   * Dizideki her kayıtta `kayit_id`, `il_anahtari`, `buyukluk` ve `zaman` alanları eksiksiz ve geçerli tiplerde bulunmalıdır.
3. **Zaman Damgası Kontrolü:**
   * Kayıtlar bayat (eski) olmamalı, ISO 8601 UTC standardında olmalıdır.

## Hata / Red Durumu (Geri Gönderme Zarfı)
Doğrulama kurallarından herhangi biri ihlal edilirse işlem durdurulur ve Ajan 1'e standart red zarfı iletilir:
* `durum`: "red"
* `hedef_ajan`: "ajan1"
* `gerekce`: Sözleşmeye aykırılık gerekçesi
* `sorunlu_alanlar`: Hatalı veya eksik alanların listesi
* Kayıt dosyası: `logs/ajan2-red-kaydi.json`
