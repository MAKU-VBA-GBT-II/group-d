---
name: ajan1-teslim
description: Doğrulanmış TR61 tarihsel deprem kayıtlarını ve 43 ilçe diri fay / ESHM20 PGA tehlike özetini docs/mesaj-bicimi.md (v1.1) task_result sözleşmesi, göreceli yollar, tool_trace ve source_ref kanıtlarıyla Çekirdek ve Ajan 2'ye teslim eder.
---

# Ajan 1 — Teslim (TR61 Tarihsel Deprem + İlçe Tehlike Paketi)

Bu skill, `ajan1-isleme` aşamasından geçen TR61 deprem kayıtlarını ve 43 ilçe diri fay / ESHM20 PGA tehlike metriklerini Çekirdek üzerinden Ajan 2 ve Ajan 3'e doğrudan aktarılabilecek `docs/mesaj-bicimi.md` (v1.1) `task_result` JSON mesajına dönüştürür.

## Zarf (`envelope`) ve Yük (`payload`) kuralları

- `envelope`: `msg_id` (UUID4), `created_at` (ISO 8601 UTC), `source_agent: "ajan1"`, `target_agent: "cekirdek"`, `run_id` (Çekirdek'ten `--run-id`), `seq` (`--seq`), `msg_type: "task_result"`, `schema_version: "1.0"`.
- `payload`:
  - `task_id` (UUID4), `status` (`"success"` | `"partial"` | `"failed"`).
  - `output`:
    - `kayit_sayisi` (= `len(kayitlar)`), `records` (= `len(kayitlar)`), göreceli POSIX `data_ref`, `summary`, `kayitlar[]` (her kayıtta zorunlu 11 alan + `ilce_anahtari` ve `resmi_ilce_eslesti`).
    - `bolge`: TR61 il dağılımı, resmi ilçe eşleşme sayıları ve UTC tarih aralığı.
    - `kaynak_ozeti`: Kandilli ve AFAD ham tekil kayıt sayıları, UTC tarih aralıkları, iki kaynakta ortak olup tek sayılan deprem sayısı, denizden elenen AFAD kayıt sayısı ve AFAD katalog durumu (#121).
    - `ilce_tehlike_ozeti[]`: 43 resmi TR61 ilçesi için PGA (475y/2475y/72y, `g`), Ss/S1 (`g`), tehlike sınıfı, en yakın diri fay mesafesi (`km`) / kayma hızı (`mm/yıl`), 10/25/50 km fay segment sayıları (`adet`), tarihsel ve son 10 yıl deprem sayıları (`adet`) ile en büyük deprem (`maks_buyukluk`, `maks_buyukluk_turu`, `maks_buyukluk_tarihi`) istatistikleri.
    - `ilce_tehlike_birimleri`: Teminat önerisi cümlelerinde (#111) kullanılacak ilçe metriklerinin açık birim sözlüğü (`km`, `adet`, `g`, `mm/yıl`, `M`, `log10(J)`, `derece (WGS84)`).
    - `tehlike_kaynaklari[]`, `ilce_tehlike_data_ref` (`data/ajan1/tr61/tr61-ilce-tehlike.json`), `diri_fay_geojson_ref` (`data/ajan1/tr61/tr61-diri-faylar.geojson`).
  - `tool_trace[]`: `robots-check`, arşiv/canlı toplama ve tehlike/fay izlerini içerir.
  - `source_ref`: Birincil kaynak `url` ve taze UTC `fetched_at`.
  - `retry_metadata` *(red sonrası koşularda)*: `red_turu`, `max_tur`, `limit_asildi`, `hedef_ajan`, `onceki_gerekce`, `sorunlu_alanlar`.

## Üretilen kalıcı veri dosyaları (`data/ajan1/tr61/`)

- `data/ajan1/tr61/tr61-deprem-arsivi-task-result.json` — Ortak Ajan 1 `task_result` zarfı (tüm TR61 kayıtları + 43 ilçe tehlike özeti)
- `data/ajan1/tr61/tr61-deprem-arsivi.csv` — BOM'suz UTF-8 tarihsel TR61 deprem tablosu
- `data/ajan1/tr61/tr61-deprem-ozet.json` — İl, 43 ilçe, kaynak, büyüklük ve yıl dağılımı özeti
- `data/ajan1/tr61/tr61-ilce-tehlike.json` ve `tr61-ilce-tehlike.csv` — 43 ilçe diri fay + ESHM20 PGA/Ss/S1 + tarihsel deprem özeti
- `data/ajan1/tr61/tr61-diri-faylar.geojson` — TR61 + 50 km tampon bölgesindeki GEM/EMME diri fay segmentleri

## Geliştirici ve CI doğrulama komutları (Zincir dışında)

> Not: Üç ajanlı zincir çalışması sırasında Ajan 1 bu komutları ayrıca çalıştırmaz (Çekirdek ortak zarf sözleşmesini otomatik doğrular; büyük JSON çıktısı satır satır okunmaz).

```bash
python src/acp_cekirdek.py --check
python src/acp_cekirdek.py --validate-message data/ajan1/tr61/tr61-deprem-arsivi-task-result.json
python -m unittest discover -s tests
```
