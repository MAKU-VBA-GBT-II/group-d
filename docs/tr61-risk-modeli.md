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

Ajan 3 bağımsız uygulaması Ajan 2 hesap fonksiyonunu çağırmamalı; ham Ajan 1 kayıtları, tehlike katmanı ve poliçe CSV ile girdileri ve formülü bağımsız doğrulamalıdır. Arşiv özetlerinin ham kayıtlardan doğrulanması, kaynak tazeliği, kaynak izleri ve ortak mesaj sözleşmesi entegrasyonu henüz tamamlanmadı. #89 ve #93 açık kalmalıdır.
