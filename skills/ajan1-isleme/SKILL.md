---
name: ajan1-isleme
description: TR61 (Antalya, Isparta, Burdur) deprem kayıtlarını 43 resmi ilçeye normalleştirir, GEM/EMME diri fay mesafeleri ile EFEHR ESHM20 PGA/Ss/S1 sismik tehlike metriklerini ilçe bazında birleştirir ve ortak mesaj sözleşmesine göre doğrular.
---

# Ajan 1 — Veriyi İşleme (TR61 İlçe Çözünürlüğü ve Tehlike Katmanı)

Bu skill, `ajan1-alma` ile toplanan TR61 tarihsel/canlı deprem kayıtlarını ve jeolojik tehlike verilerini `docs/mesaj-bicimi.md` (v1.1) Bölüm 3.1 ve Issue #89 kurallarına göre işler ve doğrular.

## İşleme ve doğrulama kuralları

1. **TR61 bölge süzgeci ve 43 resmi ilçe normalizasyonu (`src/ajan1_tehlike.py`, `src/ajan1_arsiv.py`):**
   - Yalnızca kaynağı açıkça **Antalya (19 ilçe)**, **Burdur (11 ilçe)** veya **Isparta (13 ilçe)** illerinden birini belirten kayıtlar alınır; deniz (`AKDENIZ`) ve komşu iller dışlanır.
   - KOERI arşivindeki `KÖY- (BURDUR)` / `KÖY- (ISPARTA)` (sonda tireli merkez köy kayıtları) ile `BURDUR (BURDUR)` / `ISPARTA (ISPARTA)` kayıtları resmi **`Merkez`** ilçeye eşlenir.
   - Eski yazımlar (`KALE` → `Demre`, `SARKI KARAAGAC` → `Şarkikaraağaç`) resmi ilçe adına normalleştirilir; her kayda `ilce`, `ilce_anahtari` (ASCII büyük harf) ve `resmi_ilce_eslesti` (bool) eklenir.
   - Koordinattan il/ilçe tahmin edilmez veya uydurulmaz.
2. **Çapraz kaynak tekilleştirme ve zaman dönüşümü:**
   - KOERI `zeqdb` (UTC), Kandilli `lst0.asp` (TRT → UTC) ve AFAD APIv2 (UTC) kayıtları önce `kayit_id`, ardından ±15 sn ve ±0.25° çapraz kaynak eşiğiyle tekilleştirilir.
   - Tarihsel modda `olay_zamani` 1900'den günümüze uzanır; veri tazeliği `source_ref.fetched_at` ve `uretim_zamani` (UTC) üzerinden denetlenir.
3. **Diri fay ve olasılıksal sismik tehlike (43 ilçe):**
   - Her ilçe merkezi için GEM/EMME diri fay segmentlerine en kısa jeodezik mesafe (`en_yakin_fay_km`), 10/25/50 km içindeki fay segment sayıları, en yakın fay türü ve kayma hızı (`mm/yıl`) hesaplanır.
   - EFEHR ESHM20 50 yıllık aşılma olasılığı eğrilerinden log-log enterpolasyonla `pga_475_g` (DD-2, %10/50y), `pga_2475_g` (DD-1, %2/50y), `pga_72_g` (DD-3, %50/50y), `ss_475_g` (`SA[0.20s]`), `s1_475_g` (`SA[1.00s]`) ve `tehlike_sinifi` üretilir.
   - İlçe bazında tarihsel deprem sayısı (`adet`), son 10 yıl deprem sayısı (`adet`), $M \ge 3 / 4 / 5$ sayıları, azami büyüklük (`maks_buyukluk`, ölçeği `maks_buyukluk_turu` ve zamanı `maks_buyukluk_tarihi`), ortalama büyüklük, ortalama derinlik (`km`) ve Gutenberg-Richter sismik enerji ($\log_{10} E_{\text{J}}$) hesaplanır.
   - **Eksiksizlik ve birim sözleşmesi (Issue #111):** `validate_tr61_district_hazard_completeness()` ile 43 resmi ilçenin tamamında `en_yakin_fay_km` (`km`), `deprem_sayisi` (`adet`), `son_10_yil_deprem_sayisi` (`adet`), `maks_buyukluk` + `maks_buyukluk_turu` (`Mw`/`Ms`/`ML`/`MD`/`Mb`/`xM`), `pga_475_g` (`g`) ve `enlem`/`boylam` (`derece (WGS84)`) değerlerinin eksiksiz ve sonlu olduğu doğrulanır; birim tablosu `HAZARD_FIELD_UNITS` üzerinden `birimler` / `ilce_tehlike_birimleri` alanıyla aktarılır.
4. **Sayısal sınırlar ve zorunlu alanlar (Bölüm 3.1 & 6.2):**
   - `enlem` ∈ [-90, 90], `boylam` ∈ [-180, 180], `derinlik_km` ∈ [0, 1000], `buyukluk` ∈ [-10, 10] dışındaki veya sonlu olmayan kayıtlar elenir.
   - Zorunlu 11 alan: `kayit_id`, `olay_zamani`, `enlem`, `boylam`, `derinlik_km`, `buyukluk`, `il`, `ilce`, `il_anahtari`, `kaynak`, `uretim_zamani`.

## Doğrulama komutları

```bash
python -m unittest tests/test_ajan1_tr61_arsiv.py tests/test_ajan1_tehlike.py tests/test_ajan1_toplayici.py tests/test_ajan1_hafta2.py
python src/acp_cekirdek.py --validate-message data/ajan1/tr61/tr61-deprem-arsivi-task-result.json
```
