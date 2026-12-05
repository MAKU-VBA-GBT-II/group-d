---
name: ajan1-isleme
description: Ajan 1'in ham AFAD ve Kandilli gözlemlerini docs/mesaj-bicimi.md (v1.1) Bölüm 3.1 şemasına dönüştürür, il_anahtari normalizasyonu yapar ve eksik/eski/geçersiz kayıtları ayıklar.
---

# Ajan 1 — Veriyi İşleme

Bu skill, `ajan1-alma` ile toplanan ham AFAD ve Kandilli deprem satırlarını `docs/mesaj-bicimi.md` (v1.1) Bölüm 3.1 ve `docs/veri-sozlugu.md` kurallarına göre işler ve doğrular.

## İşleme ve normalizasyon kuralları

1. **Zaman dönüşümü:** AFAD `Tarih(TS)` ve Kandilli `YYYY.MM.DD HH:MM:SS` (UTC+3 / TRT) zamanları ISO 8601 UTC (`Z` son ekli) biçimine çevrilerek `olay_zamani` (ve eş-alan `tarih_saat`) alanına yazılır.
2. **Coğrafi ayrıştırma (`il`, `ilce`, `il_anahtari`):**
   - Yalnızca kaynağın açıkça Türkiye'nin 81 ilinden birini parantez içinde verdiği satırlar (`İlçe (İl)` veya `KÖY-İLÇE (İL)`) alınır.
   - Deniz veya yurt dışı kayıtlarda koordinattan il/ilçe tahmin edilmez veya uydurulmaz.
   - `il_anahtari`, `data/policeler.csv` ve `src/ajan2_analiz.py` (`normalize_turkish_key`) ile birebir uyumlu olacak şekilde ASCII büyük harf olarak üretilir (örn. `Malatya` → `MALATYA`, `Kahramanmaraş` → `KAHRAMANMARAS`).
3. **Zorunlu 11 içerik alanı (Bölüm 3.1 & 6.2):**
   - `kayit_id`, `olay_zamani`, `enlem`, `boylam`, `derinlik_km`, `buyukluk`, `il`, `ilce`, `il_anahtari`, `kaynak` (`"afad"` | `"kandilli"` | `"mgm"`), `uretim_zamani` (ISO 8601 UTC).
4. **Bayat ve geçersiz veri ayıklama:**
   - Gelecek tarihli, 14 günden eski (`olay_zamani` veya `uretim_zamani`), geçersiz koordinatlı (`enlem` [-90, 90], `boylam` [-180, 180]), negatif derinlikli veya yinelenen `kayit_id`'li kayıtlar teslim edilmez.
   - Meteorolojik uyarılar (MGM) deprem kayıt dizisine (`kayitlar[]`) karıştırılmaz.

## Doğrulama komutları

```bash
python -m unittest tests/test_ajan1_toplayici.py
python src/acp_cekirdek.py --validate-message data/ajan1/afad/afad-canli-task-result.json
```
