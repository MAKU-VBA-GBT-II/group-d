---
name: ajan1-teslim
description: Doğrulanmış Ajan 1 deprem kayıtlarını docs/mesaj-bicimi.md (v1.1) task_result sözleşmesi, göreceli yollar, retry_metadata, tool_trace ve source_ref kanıtlarıyla Çekirdek ve Ajan 2'ye teslim eder.
---

# Ajan 1 — Teslim (İnşa Haftası 2)

Bu skill, `ajan1-isleme` aşamasından geçen kayıtları Çekirdek üzerinden Ajan 2'ye doğrudan aktarılabilecek `docs/mesaj-bicimi.md` (v1.1) `task_result` JSON mesajına dönüştürür.

## Zarf (`envelope`) ve Yük (`payload`) kuralları

- `envelope`: `msg_id` (UUID4), `created_at` (ISO 8601 UTC), `source_agent: "ajan1"`, `target_agent: "cekirdek"`, `run_id` (Çekirdek'ten `--run-id` ile gelen oturum UUID4'ü), `seq` (`--seq` ile gelen ardışık tamsayı), `msg_type: "task_result"`, `schema_version: "1.0"`.
- `payload`:
  - `task_id` (UUID4), `status` (`"success"` | `"partial"` | `"failed"`).
  - `output`: `kayit_sayisi` (= `len(kayitlar)`), `records` (= `len(kayitlar)`), göreceli POSIX `data_ref`, `summary` ve `kayitlar[]`.
  - `tool_trace[]`: `red-zarfi-okuma` (varsa), `robots-check` ve her toplama denemesinin izini içerir. İzsiz iş yapılmamış sayılır.
  - `source_ref`: Tek kaynağa ait `url` ve `fetched_at` (ISO 8601 UTC).
  - `retry_metadata` *(red sonrası koşularda)*: `red_turu`, `max_tur`, `limit_asildi`, `hedef_ajan`, `onceki_gerekce`, `sorunlu_alanlar`.

## Başarısızlık ve üst sınırda kontrollü duruş

- `robots.txt` engeli, zaman aşımı, boş sonuç veya geri gönderme üst sınırı aşımı (`tur > max_tur`) durumlarında program çökmez; `status: "failed"`, `kayit_sayisi: 0`, `kayitlar: []`, gerekçeli `summary` ve sıfır dışı `exit_code`'lu `tool_trace` üretir.

## Teslim öncesi zorunlu kontroller

```bash
python src/acp_cekirdek.py --check
python src/acp_cekirdek.py --validate-message data/ajan1/afad/afad-canli-task-result.json
python src/acp_cekirdek.py --validate-message data/ajan1/kandilli/kandilli-canli-task-result.json
python -m unittest tests/test_ajan1_toplayici.py tests/test_ajan1_hafta2.py tests/test_ajan2.py
```
