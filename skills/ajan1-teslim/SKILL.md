---
name: ajan1-teslim
description: Doğrulanmış Ajan 1 deprem kayıtlarını docs/mesaj-bicimi.md (v1.1) task_result sözleşmesiyle, tool_trace ve source_ref kanıtlarıyla Çekirdek ve Ajan 2'ye teslim eder.
---

# Ajan 1 — Teslim

Bu skill, `ajan1-isleme` aşamasından geçen kayıtları `docs/mesaj-bicimi.md` (v1.1) sözleşmesine birebir uygun `task_result` JSON mesajına dönüştürür ve teslim öncesi Çekirdek + Ajan 2 doğrulamasından geçirir.

## Zarf (`envelope`) ve Yük (`payload`) kuralları

- `envelope`: `msg_id` (UUID4), `created_at` (ISO 8601 UTC), `source_agent: "ajan1"`, `target_agent: "cekirdek"`, `run_id` (UUID4), `seq` (≥ 1 tam sayı), `msg_type: "task_result"`, `schema_version: "1.0"`.
- `payload`:
  - `task_id` (UUID4), `status` (`"success"` | `"partial"` | `"failed"`).
  - `output`: `kayit_sayisi` (= `len(kayitlar)`), `records` (= `len(kayitlar)`), `data_ref`, `summary` ve `kayitlar[]`.
  - `tool_trace[]`: En az 1 araç kaydı (`tool`, `command`, `started_at`, `finished_at`, `exit_code`). İzsiz iş yapılmamış sayılır.
  - `source_ref`: Tek kaynağa ait `url` ve `fetched_at` (ISO 8601 UTC). Farklı kaynaklar ayrı `task_result` dosyalarında teslim edilir.

## Başarısız erişim ve red zarfı ayrımı

- Canlı kaynağa erişilemezse (ör. zaman aşımı) `status: "failed"`, `kayit_sayisi: 0`, `kayitlar: []` ile tam zarf + hata açıklamalı `summary` + sıfır dışı `exit_code`'lu `tool_trace` üretilir.
- Red zarfı (`durum: "red"`, `hedef_ajan`, `gerekce`, `sorunlu_alanlar`) Ajan 2 veya Ajan 3 tarafından döndürülür; `task_result` yerine kullanılmaz.

## Teslim öncesi zorunlu kontroller

1. **Core doğrulaması (V1–V7 + Bölüm 3.1):**
   ```bash
   python src/acp_cekirdek.py --validate-message data/ajan1/afad/afad-canli-task-result.json
   python src/acp_cekirdek.py --validate-message data/ajan1/kandilli/kandilli-canli-task-result.json
   ```
2. **Ajan 2 sözleşme uyumluluğu:** Tüm kayıtlar `src/ajan2_analiz.py` (`validate_input_data` ve `eligible_for_turkey`) üzerinden 0 hata ile geçmelidir.
3. **Güvenlik:** Repoda `.env` dosyası veya API anahtarı bulunmadığı teyit edilir.
