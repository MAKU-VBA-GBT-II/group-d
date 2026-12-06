---
name: ajan1-isleme
description: Ajan 1'in ham AFAD ve Kandilli gözlemlerini docs/mesaj-bicimi.md (v1.1) Bölüm 3.1 şemasına dönüştürür, 14 gün güncellik ve sınır doğrulaması uygular, il_anahtari normalizasyonu yapar.
---

# Ajan 1 — Veriyi İşleme (İnşa Haftası 2)

Bu skill, `ajan1-alma` ile toplanan ham AFAD ve Kandilli deprem satırlarını `docs/mesaj-bicimi.md` (v1.1) Bölüm 3.1 ve `docs/veri-sozlugu.md` kurallarına göre işler ve doğrular.

## İşleme ve doğrulama kuralları

1. **Zaman dönüşümü ve güncellik (14 gün kuralı):**
   - AFAD `Tarih(TS)` ve Kandilli `YYYY.MM.DD HH:MM:SS` (UTC+3 / TRT) zamanları ISO 8601 UTC (`Z` son ekli) biçimine çevrilir (`olay_zamani` ve eş-alan `tarih_saat`).
   - Gelecek tarihli veya 14 günden eski kayıtlar `_is_valid_event_metrics()` ile Ajan 1 aşamasında otomatik elenir; Ajan 2'ye bayat veri iletilmez.
2. **Coğrafi ayrıştırma (`il`, `ilce`, `il_anahtari`):**
   - Yalnızca kaynağın açıkça Türkiye'nin 81 ilinden birini parantez içinde verdiği satırlar (`İlçe (İl)` veya `KÖY-İLÇE (İL)`) alınır.
   - Deniz veya yurt dışı kayıtlarda koordinattan il/ilçe tahmin edilmez veya uydurulmaz.
   - `il_anahtari`, `data/policeler.csv` ve `src/ajan2_analiz.py` (`normalize_turkish_key`) ile birebir uyumlu olacak şekilde ASCII büyük harf olarak üretilir.
3. **Sayısal sınırlar ve zorunlu 11 alan (Bölüm 3.1 & 6.2):**
   - `enlem` ∈ [-90, 90], `boylam` ∈ [-180, 180], `derinlik_km` ∈ [0, 1000], `buyukluk` ∈ [-10, 10] dışındaki veya sonlu olmayan (`NaN`/`Inf`) kayıtlar elenir.
   - Zorunlu alanlar: `kayit_id`, `olay_zamani`, `enlem`, `boylam`, `derinlik_km`, `buyukluk`, `il`, `ilce`, `il_anahtari`, `kaynak`, `uretim_zamani`.
4. **Red zarfı gerekçesiyle yeniden doğrulama:**
   - Ajan 2 veya Ajan 3'ten red zarfı geldiğinde (`--red-zarfi`), sorunlu alanlar (`uretim_zamani`, `kaynak`, `il_anahtari` vb.) taze canlı toplama ile giderilir ve `retry_metadata` içinde kayıt altına alınır.

## Doğrulama komutları

```bash
python -m unittest tests/test_ajan1_toplayici.py tests/test_ajan1_hafta2.py
python src/acp_cekirdek.py --validate-message data/ajan1/afad/afad-canli-task-result.json
```
