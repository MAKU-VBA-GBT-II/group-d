# TR61 risk modeli v1 — inceleme taslağı

Bu model eğitim amaçlı göreli endekstir; aktüeryal kalibrasyon veya gerçek tarife değildir. Ağırlıklar uzman onayı almamış tasarım tercihleridir. PGA ve fay yakınlığına ağırlık verilmesi fiziksel tehlikeyi öne çıkarır; ilişkili deprem göstergelerinin çifte sayım riski vardır. Duyarlılık analizi gereklidir.

Girdi: Ajan 1 payload.output.ilce_tehlike_ozeti ve sentetik poliçe CSV. Anahtar (il_anahtari, ilce_anahtari). Her iki girdide 43 ilçenin tamamı gerekir. Tekil poliçe ID ve tekil tehlike ilçesi gerekir.

C(x)=min(1,max(0,x)).
- PGA: C(pga_475_g / 0.8), ağırlık 30.
- Fay: 1-C(en_yakin_fay_km / 50), ağırlık 10.
- Fay yoğunluğu: C(fay_sayisi_25km/20), ağırlık 5.
- Sıklık: C(ln(1+son_10_yil_deprem_sayisi)/ln(1001)), ağırlık 10.
- Maksimum: C(maks_buyukluk/8), ağırlık 10.
- Ortalama: C(ort_buyukluk/8), ağırlık 5.
- Derinlik: 1-C(ort_derinlik_km/70), ağırlık 5.
- Enerji: C((toplam_sismik_enerji_log10-8)/10), ağırlık 10.
- Yaş: bina poliçelerinde C(bina_yasi/60) ortalaması, bina poliçesi yoksa 0, ağırlık 10.
- Branş: Konut 0.8, İş Yeri 1, DASK 1, Kasko 0.3, Trafik 0; poliçe ortalaması, ağırlık 5.

Deprem sayısı sıfır ise maksimum, ortalama, derinlik ve enerji bileşenleri uygulanmaz (0 katkı); PGA ve fay korunur. Eksik sayısal girdi reddedilir. Risk = round(max(20,min(95,ağırlıklı toplam)),1); katsayı = round(1+0.0085*risk,2). Python round kullanılır. İlçe başına tek sonuç, poliçe ID listesi ve bileşenler. Bu katsayı deprem teminatı olmayan sözleşmelere gerçek fiyat uygulaması değildir.

Ajan 3 bağımsız uygulaması Ajan 2 hesap fonksiyonunu çağırmamalı; ham Ajan 1 kayıtları, tehlike katmanı ve poliçe CSV ile girdileri ve formülü bağımsız doğrulamalıdır. Ham arşivde resmî ilçe eşleşmeleri, kayıt sayısı, büyüklük bantları, maksimum/ortalama büyüklük, ortalama derinlik, enerji ve son 10 yıl sıklığı Ajan 2 tarafından yeniden kontrol edilir. Ortak mesaj sözleşmesinin TR61 uzantısı ve Ajan 3 bağımsız denetimi henüz tamamlanmadı. #89 ve #93 açık kalmalıdır.


## Denetim için sabit girdiler

- Ham gerçek arşiv: `data/ajan1/tr61/tr61-deprem-arsivi-task-result.json`.
- Tehlike katmanı: `data/ajan1/tr61/tr61-ilce-tehlike.json` (GEM/EMME ve EFEHR ESHM20; kaynak ayrıntıları JSON içinde).
- Sentetik portföy: `data/policeler-tr61.csv` (250 poliçe, 43 ilçe, seed 42; gerçek müşteri verisi değildir).
- Tekrar üretim: `python src/simulasyon.py --tr61 --cikti data/policeler-tr61.csv`.
- Analiz: `python src/ajan2_analiz.py --input data/ajan1/tr61/tr61-deprem-arsivi-task-result.json --policeler data/policeler-tr61.csv --output logs/tr61-analiz.json`.
- CI: fe77271 commitinde 8/8 kontrol, 136 test ve gerçek arşiv entegrasyonu başarılı; kalıcı CSV yeniden üretilen dosyayla bayt düzeyinde eşit.

## Ajan 3 ve çekirdek için sözleşme önerisi (onay bekliyor)

`output.model=tr61-v1-taslak` ile eski il/branş modelinden ayrılır. `output.bolge_riskleri` 43 tekil ilçe içerir; `police_turu=Karma` ilçe portföyünün toplamını ifade eder, tekil sigorta branşı değildir. İlçe anahtarı, bileşenler, poliçe kimlikleri ve ham kayıt kimlikleri korunur. Eski Ajan 3 formülü TR61 için kullanılmamalıdır. Eylül ve Ayşe bu uzantıyı kendi bileşenlerinde doğrulamalıdır. Gerçek ACP onayı henüz yoktur.


## 20 Aralık 2026 — doğrulama ve duyarlılık sonuçları

Kod referansı: `ac5f57fb3fa2182cdf2ff5fce5d838e598a3c125`.
Bu committe 8/8 CI kontrolü başarılı; Ubuntu Python 3.11 günlüğünde 141 test başarılı.
[CI günlüğü](https://github.com/MAKU-VBA-GBT-II/group-d/actions/runs/50665722030/job/156338324126).

Gerçek TR61 tehlike arşivi ve 250 sentetik poliçe ile 10 ağırlık ayrı ayrı ±%20 değiştirilmiş, her senaryoda ağırlık toplamı 100'e normalize edilmiştir. 20 senaryo × 43 ilçe değerlendirilmiştir.

| Bileşen | En büyük mutlak risk puanı sapması |
|---|---:|
| PGA | 1.6 |
| Fay yakınlığı | 1.2 |
| Sıklık | 0.9 |
| Maksimum büyüklük | 0.6 |
| Ortalama büyüklük | 0.3 |
| Derinlik | 0.5 |
| Enerji | 0.5 |
| Fay yoğunluğu | 0.4 |
| Bina yaşı | 0.6 |
| Poliçe türü | 0.5 |

Bu tek-değişkenli analiz kalibrasyon veya sıralama kararlılığı kanıtı değildir. Bağımsız Ajan 3 denetimi ve canlı ACP koşusu beklenmektedir.

CSV başlıkları, satır uzunluğu, zorunlu model alanları, poliçe kimliği, ilçe, branş ve bina yaşı doğrulanır. Poliçe hataları Ajan 2'ye, kaynak verisi hataları Ajan 1'e yönlendirilir. Varsayılan kapsam 43 ilçedir; CLI'da açıkça `--allow-subset` verilirse CSV kapsamındaki ilçeler analiz edilir. Bu seçenek henüz Streamlit/Ajan 3 entegrasyonunda doğrulanmamıştır.


## TL prim ve poliçe önerisi (ek taslak)
CSV için prim_tutari zorunlu, sonlu ve negatif olmayan TL tutarıdır. İlçe mevcut ortalama primi aritmetik ortalamadır; önerilen ortalama prim = yuvarlanmamış mevcut ortalama × ilçe prim katsayısı, iki ondalığa yuvarlanır. Öneri eşikleri 40 ve 65 eğitim amaçlı seçilmiştir; teminat incelemesi önerisidir, gerçek fiyat teklifi veya aktüeryal tarife değildir. PDF indirme arayüz entegrasyonunda bekler. Bağımsız denetim bu yeni alanları da kapsamalıdır.
