# TR61 V3 teminat önerisi sözleşmesi (#111)

Öneri cümlelerini Ajan 2, [skill'e](../skills/ajan2-teminat-onerisi/SKILL.md) göre yazar. Sayıları ve kararı Python hazırlar, cümleler çıktıya girmeden önce `src/ajan2_oneri.py` ile denetlenir. V3'te sabit öneri kalıbı yoktur. V1 ve V2 kalıpları yalnızca eski kayıtların denetimi için kalır.

## Akış

Sıra | Kim | İş
---|---|---
1 | Python | `ajan2_analiz.py --tr61-v3`: katsayı, karar ve `risk_nedenleri`. Cümle alanları boştur, `oneri_durumu.durum` = `bekliyor`
2 | Python | `ajan2_oneri.py hazirla`: dörder ilçelik `bilgi_N.json`
3 | Ajan | `cumle_N.json`
4 | Python | `ajan2_oneri.py denetle` ve `ekle`: `oneri_durumu.durum` = `tamam`

Tam portföyde 190 öneri yazılır: 43 ilçe ve karar verilen 147 poliçe. Kasko ve Trafik poliçelerine cümle yazılmaz, süreleri ilçe sayılarına girer.

## Çıktıya eklenen alanlar

Alan | İçerik
---|---
`bolge_riskleri[].risk_nedenleri` | Riski 43 ilçe ortalamasından en çok uzaklaştıran üç bileşen: `bilesen` ve `fark` (risk puanı, artı yükseltir, eksi düşürür)
`bolge_riskleri[].police_onerisi` | İlçe önerisi. Cümleler eklenene kadar `null`
`teminat_kararlari[].oneri` | Poliçe önerisi. Kasko'da `null`
`teminat_kararlari[].bitis_tarihi`, `suresi_dolmus` | CSV'deki tarih ve değerlendirme gününden önce dolup dolmadığı
`oneri_durumu` | `durum`, `degerlendirme_tarihi` (Ajan 2 zarfının `created_at` günü, UTC), `cumle_sayisi`

`branslar` içinde öneri metni yoktur, yalnızca `police_sayisi` bulunur. Poliçe CSV'sinde bu adım için `bitis_tarihi` zorunludur (`YYYY-AA-GG`).

## Ajan 2'nin cümle denetimi

- Bütün ilçe ve poliçelerin önerisi var, fazladan anahtar yok.
- En fazla üç cümle ve 420 karakter, en az iki somut veri.
- Her sayı birimine göre o ilçenin veya poliçenin verisiyle eşleşiyor. Örneğin `km` yalnızca fay uzaklığı veya deprem derinliği, `yaş` yalnızca bina yaşı olabilir. İlçe önerisinde toplam, süresi dolmuş ve karar sayıları birbirinin yerine kullanılamaz.
- Tarih, "ortalamanın" ve "medyanının" altında / üstünde ifadeleri doğru.
- Karar yönü `karar` ile aynı. DASK'ta azaltma veya iptal yok.
- Süresi dolmuş poliçede bu yazıyor ve yenileme diğer önerilerden önce geliyor.
- Fiyat, TL, prim, poliçe numarası ve ödeme garantisi yok.
- Bina yaşı poliçeye yüklenmiyor ("23 yaşındaki DASK poliçesi"), DASK büyük harfle, Merkez ilçeler il adıyla, ilçe adının eki doğru yazılıyor.
- İlçe adı çıkarılınca aynı kalan iki cümle yok. Yalnızca sayıları farklı bir kalıp en fazla üç kez kullanılıyor.

Denetim kurala bağlıdır, dilin akıcılığını ölçmez. Yazıyla yazılmış sayıları ("iki poliçe") veriyle karşılaştırmaz, bu yüzden skill sayıların rakamla yazılmasını ister.

## Ajan 3 denetimi

Ajan 3, Ajan 2'nin denetim kodunu çağırmadan şu durumlarda red verir:

- `oneri_durumu.durum` `tamam` değil ya da bir öneri boş.
- Cümledeki bir sayı veya tarih ham veriyle uyuşmuyor.
- Önerinin yönü `karar` alanından farklı.
- `suresi_dolmus` CSV'deki tarihle uyuşmuyor ya da süresi dolmuş poliçede yenileme önce önerilmemiş.
- İlçe adı dışında aynı olan iki öneri var.
- Sayı doğru ama yanlış şeye bağlanmış, örneğin `katsayı 5,3` (5,3 en büyük deprem).
- Başka bir ilçenin veya ilin adı geçiyor, ya da poliçe ve bina sayısı yazıyla yazılmış ("iki poliçe").
- Fiyat, prim, ödeme garantisi veya poliçe numarası yazılmış, ya da iki somut veriden azı var.

Kod: `src/ajan3_oneri.py`. "Riski artırıyor" gibi durum anlatan ifadeler karar sayılmaz.

## Zincire bağlama

Çekirdek, `--tr61-v3` akışında Ajan 2'den skill'deki adımları ister ve `--klasor` olarak oturum klasörünün altını verir. Tam portföy 11 parçadır, adımın toplam zaman aşımı buna göre ayarlanmalıdır. Red dönerse Ajan 2 yalnızca sorunlu cümleleri düzeltip `ekle` komutunu yeniden çalıştırabilir.
