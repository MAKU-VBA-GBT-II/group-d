# TR61 V3 teminat kararı kuralı (#110)

Kural adı: `teminat-puan-v1`. Ajan 2, V3 koşusunda her uygun poliçe için `artır`, `koru` veya `azalt` kararı ve gerekçesini üretir. Eşikler eğitim amaçlıdır, uzman kalibrasyonu değildir. Karar bir teklif, fiyat veya ödeme garantisi değildir.

Bu karar [ilçe katsayısından](tr61-katsayi-sozlesmesi.md) ayrıdır. Katsayısı 1'in altında olan bir ilçede de `artır` çıkabilir.

## Kapsam

Poliçe türü | Karar
---|---
DASK | `artır` veya `koru`. `azalt` hiçbir zaman verilmez.
Konut, İş Yeri | `artır`, `koru` veya `azalt`
Kasko | Karar yok (`karar: null`). Yalnızca deprem teminatı olup olmadığı bildirilir.
Trafik | Listede yer almaz, yalnızca sayısı yazılır.

## Puanlar

Girdi | −1 | 0 | +1
---|---|---|---
`risk`: ilçenin yayımlanan katsayısı | 0,95'in altı | 0,95–1,05 | 1,05'in üstü
`bina_yasi` | 10 ve altı | 11–24 | 25 ve üstü
`teminat`: teminat ÷ aynı türün medyanı | 0,75'in altı | 0,75–1,25 | 1,25'in üstü

`toplam = risk + bina_yasi − teminat`

Medyan, aynı türdeki poliçelerin 43 ilçelik referans portföydeki medyanıdır. Referans portföy katsayıdakiyle aynıdır, bu yüzden tek ilçe seçildiğinde kararlar değişmez. Oran, karşılaştırmadan önce iki ondalığa yuvarlanır.

## Karar sırası

İlk uyan satır geçerlidir.

Sıra | Koşul | `karar` | `neden`
---|---|---|---
1 | Konut veya İş Yeri poliçesinde deprem teminatı yok | `artır` | `deprem-teminati-yok`
2 | `toplam` ≥ 2 | `artır` | `puan`
3 | `toplam` −1, 0 veya 1 | `koru` | `puan`
4 | `toplam` ≤ −2 ve tür DASK | `koru` | `dask-azaltilmaz`
5 | `toplam` ≤ −2 | `azalt` | `puan`

Bu puanlarla yüksek riskli ilçede (`risk` = 1) `azalt` çıkamaz. Düşük riskli ilçede `artır` yalnızca deprem teminatı yoksa çıkar.

## DASK

DASK zorunlu sigortadır. Kural DASK için iptal, azaltma veya yasal tutarın altına inme önermez. DASK bedeli brüt alana ve yapı türüne göre güncel tarifeyle belirlenir. Bu bilgiler portföyde olmadığı için program yasal tutarı hesaplamaz. DASK'ta `artır`, sigorta bedelinin güncel tarifeye ve doğru beyana göre yenilenmesi demektir, azami teminatın aşılması anlamına gelmez.

## Çıktı

`payload.output.teminat_kararlari`: Trafik dışındaki her poliçe için bir satır.

Alan | İçerik
---|---
`il_anahtari`, `ilce_anahtari`, `police_id`, `police_turu` | Kimlik. Poliçe kimliği genel raporda gösterilmez.
`deprem_teminati` | `true` veya `false`
`karar`, `neden`, `gerekce` | Karar, yukarıdaki neden kodu ve okunabilir gerekçe
`girdiler` | `prim_katsayisi`, `bina_yasi`, `teminat_tutari`, `tur_medyani`, `teminat_orani`. Kasko'da `null`.
`puanlar` | `risk`, `bina_yasi`, `teminat`, `toplam`. Kasko'da `null`.

`payload.output.teminat_ozeti`: `kural`, `tur_medyanlari`, `artir`, `koru`, `azalt`, `kasko_deprem_teminati_var`, `kasko_deprem_teminati_yok`, `trafik_kapsam_disi`.

`teminat_tutari` ve `tur_medyani` poliçe fiyatı değil, sigorta teminatıdır (TL).

Poliçe CSV'sinde `teminat_tutari` ve `deprem_teminati` sütunları zorunludur. Kararı verilen türlerde teminat pozitif olmalıdır. `deprem_teminati`, Trafik dışında `Evet` veya `Hayır` olmalıdır. DASK'ta `Hayır` değeri çelişkili sayılır ve red verilir.

## Örnek portföy sonucu

250 poliçenin 147'si karar kapsamındadır: 42 `artır`, 92 `koru`, 13 `azalt`. 52 Kasko poliçesinin 28'inde deprem teminatı var, 24'ünde yok. 51 Trafik poliçesi kapsam dışıdır.

Poliçe | Katsayı | Bina | Teminat oranı | Karar
---|---:|---:|---:|---
Gazipaşa, Konut | 0,69 | 4 | 0,26 | `artır` (deprem teminatı yok)
Döşemealtı, DASK | 1,08 | 26 | 0,90 | `artır`
Akseki, İş Yeri | 0,91 | 5 | 1,69 | `azalt`
İbradı, DASK | 0,85 | 18 | 1,34 | `koru` (DASK azaltılmaz)

## Ajan 3 denetimi

Ajan 3 medyanları, puanları ve kararları ham CSV'den bağımsız hesaplar. Bir karar, neden, girdi, puan veya özet sayısı uyuşmazsa hangi poliçede neyin farklı olduğunu yazarak red verir. Trafik poliçesine karar verilmişse veya DASK'ta `azalt` varsa da red verir. Bütün kararlar aynı yöndeyse raporda uyarı gösterir.

Öneri cümleleri ve süresi dolmuş poliçeler: [öneri sözleşmesi](tr61-oneri-sozlesmesi.md).
