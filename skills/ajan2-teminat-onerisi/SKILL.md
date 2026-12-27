---
name: ajan2-teminat-onerisi
description: TR61 V3 koşusunda her ilçe ve her DASK, Konut, İş Yeri poliçesi için veriye dayanan kısa teminat önerisi cümlelerini yazma becerisi.
version: 1.1
---

# Ajan 2: Teminat Önerisi Yazma Becerisi (Skill)

**Sorumlu:** Gülbahar VAROL (Ajan 2 — Veri İşleme ve Eşleme)
**Ne zaman:** `ajan2_analiz.py --tr61-v3` başarıyla bittikten sonra, Ajan 3'e teslimden önce.

Python sayıları ve `artır` / `koru` / `azalt` kararını hazırlar. Sen yalnızca cümleyi yazarsın. Hesap yapma, kararı değiştirme, bilgi dosyasında olmayan bir şey ekleme.

## Adımlar

Aşağıdaki `ORTAK` yerine her komutta şunları yaz (yolları Çekirdek verir):

`--input <Ajan 2 çıktısı> --ajan1-input <Ajan 1 çıktısı> --policeler <analiz edilen CSV> --klasor <oturum klasörü>/oneri`

1. `python src/ajan2_oneri.py hazirla ORTAK` komutunu çalıştır. Klasörde `bilgi_1.json`, `bilgi_2.json`, ... oluşur.
2. `bilgi_1.json` dosyasını oku ve `cumle_1.json` dosyasını yaz. Cümleleri tek tek kendin yaz, şablon dolduran bir betik yazma.
3. `python src/ajan2_oneri.py denetle ORTAK --parca 1` komutunu çalıştır. Listelenen cümleleri düzelt, uygun çıkana kadar tekrarla.
4. Diğer parçalar için 2 ve 3'ü sırayla tekrarla.
5. `python src/ajan2_oneri.py ekle ORTAK` komutunu çalıştır. Cümleler Ajan 2 çıktısına eklenir.

Bir parça beş denemede uygun çıkmazsa dur ve kalan sorunları olduğu gibi bildir. Denetimi atlama, Ajan 2 çıktısını elle düzenleme.

`cumle_N.json` biçimi. Anahtarlar `bilgi_N.json` içindekilerle aynı olmalı, hiçbiri atlanmamalı:

```json
{
  "ilceler": {"ANTALYA/GAZIPASA": "..."},
  "policeler": {"POL-00042": "..."}
}
```

## Her öneri için kurallar

- En fazla üç cümle ve 420 karakter. İki cümle çoğu zaman yeterlidir.
- En az iki somut veri: fay uzaklığı, deprem sayısı, en büyük deprem, katsayı, bina yaşı, teminat düzeyi, eksik deprem teminatı veya bitiş tarihi.
- Ne yapılacağını açıkça söyle. Poliçede nedenini `karar_nedeni` alanından al: bina yaşı, teminat düzeyi, ilçe riski, eksik deprem teminatı. Kararla ilgisi olmayan bir veriyi "olduğu için" diye bağlama.
- Sayıları bilgi dosyasındaki gibi, rakamla ve virgülle yaz: `6,2 km`, `%31`, `18 Kasım 2025`. Yuvarlamak istersen ondalığı doğru yuvarla (`6 km`).
- Süresi dolmuşsa bunu yaz ve **önce yenilemeyi** öner, kararı ondan sonra söyle.
- Bitiş tarihi gelmemişse süresi dolmuş gibi yazma.
- Poliçe numarası, TL, prim, fiyat veya ücret yazma. Ödeme garantisi verme ("karşılanır", "kesinlikle", "garanti" gibi).
- Aynı cümleyi ilçe adını değiştirerek kullanma. Yalnızca sayıları değişen aynı kalıp en fazla üç kez kabul edilir. Her poliçede en ayırt edici bilgiyle başla.
- Kararı olumlu cümleyle söyle: "korunmalı" yaz, "azaltılmamalı" veya "artırmaya gerek yok" yazma.
- Yaş binaya aittir, poliçeye değil: "23 yaşındaki binanın DASK poliçesi" yaz, "23 yaşındaki DASK poliçesi" yazma.
- Edilgen yaz: "teminat artırılmalı". "Teminat artırmalı" yazma.
- `DASK` hep büyük harfle. Merkez ilçelerde ili de yaz: "Burdur Merkez".
- Eki ilçe adına uydur: `Kaş'ta`, `Yalvaç'ta`, `Serik'te`, `Gönen'de`, `Elmalı'da`.
- Sade Türkçe yaz. Poliçe sahibi ilk okuyuşta anlamalı.

`karar` | Cümlede kullan | Kullanma
---|---|---
`artır` | artırılmalı, yükseltilmeli. Deprem teminatı yoksa eklenmeli | azaltma
`koru` | korunmalı, sürdürülmeli | artırma, ekleme, azaltma
`azalt` | azaltılabilir, düşürülebilir | artırma, ekleme

"Yakın fay riski artırıyor" gibi bir risk açıklaması karar sayılmaz, yazılabilir.

## Türe göre yaklaşım

Örneklerdeki sayılar kendi poliçelerine aittir. Örnek cümleleri başka poliçeye kopyalama.

### DASK
Zorunlu sigortadır. Azaltma, iptal veya bekletme önerme. Bina yaşını ve depremselliği öne çıkar. `artır`, bedelin güncel tarifeye ve doğru beyana göre yenilenmesi demektir.

> Gölhisar'da en yakın fay 6,2 km uzakta ve kayıtlı en büyük deprem 5,3. 23 yaşındaki bina için DASK poliçesinin süresi 22 Mart 2025'te dolmuş; önce yenilenmeli, bedel güncel beyanla korunmalı.

### Konut
Deprem ek teminatının olup olmadığına bak, yoksa en önemli bilgi budur. Sonra bina yaşını ve teminat düzeyini değerlendir.

> Gazipaşa'da risk ortalamanın %27 altında ve en yakın fay 32 km uzakta, ancak bu konut poliçesinde deprem teminatı yok. Süresi 18 Kasım 2025'te dolduğu için önce yenilenmeli, yenilenirken deprem teminatı eklenmeli.

### İş Yeri
Teminat düzeyini ve bina yaşını öne çıkar, işin durmasıyla ilgili veri olmadığı için bu konuda tahmin yazma. `azalt` kararında düşük riski ve yüksek teminatı birlikte söyle.

> Akseki'de 5 yaşındaki binada bulunan iş yerinin teminatı benzer poliçelerin medyanının %69 üstünde, ilçe riski ise ortalamanın %8 altında. Poliçenin süresi 24 Şubat 2026'da dolmuş; yenilenirken teminat azaltılabilir.

## İlçe önerisi

İlçe adını yaz. `nedenler` listesinden riski en çok etkileyen bir iki nedeni seç, sonra `policeler` sayılarına bakarak o ilçede önce ne yapılacağını söyle. `suresi_dolmus` sıfırdan büyükse yenileme ilk sırada olsun. `artir` veya `azalt` sıfırsa o yönde öneri yazma. Etkisi `düşürüyor` olan bir nedeni riski yükselten neden gibi anlatma.

> Burdur Merkez'de katsayı 1,29 ve kayıtlı en büyük deprem 6,9. 6 poliçeden 5'inin süresi dolmuş; önce bunlar yenilenmeli, ardından 2 poliçenin teminatı artırılmalı.

Alanlar ve Ajan 3 denetimi: [TR61 V3 öneri sözleşmesi](../../docs/tr61-oneri-sozlesmesi.md).
