# TR61 V3 katsayı ve çıktı sözleşmesi (#112)

Model: `tr61-v3-taslak`. Program poliçe fiyatı vermez, yalnızca ilçenin 43 ilçe ortalamasına göre riskini gösteren bir katsayı verir. Eğitim amaçlıdır.

## Formül

1. **Risk puanı** yalnızca deprem, fay ve nüfus verisinden hesaplanır:
   - Sekiz bileşen ve ağırlıkları: `pga` 30, `fault` 10, `density` 5, `frequency` 10, `maximum` 10, `mean` 5, `depth` 5, `energy` 10. Toplam 85'tir, `100 / 85` ile çarpılarak 100'e tamamlanır.
   - Risk = `0,9 × bileşen puanı + 10 × nüfus değeri`, 20–95 arasında sınırlanır. Önce 9, sonra 1 ondalığa yuvarlanır. İlk yuvarlama, son basamaktaki toplama farkının sonucu değiştirmesini önler.
   - V2'deki bina yaşı (`age`, 10) ve poliçe türü (`branch`, 5) **kullanılmaz**, çünkü sentetik portföyden gelirler. Bileşenlerin tek tek hesabı [V2 sözleşmesindekiyle](tr61-v2-hesap-sozlesmesi.md) aynıdır.
2. **Ortalama risk** = 43 ilçenin bir ondalıklı risk puanlarının toplamı ÷ 43. Toplama `math.fsum` ile yapılır, ortalama yuvarlanmaz. Böylece sonuç satır sırasına ve Python sürümüne bağlı olmaz.
3. **Katsayı** = `round(ilçe riski / ortalama risk, 2)`.

Yuvarlamadan önce 43 katsayının ortalaması 1'dir. İki ondalığa yuvarlanınca sapma en fazla 0,01 olur.

Depodaki verilerle ortalama risk 48,77'dir. 19 ilçe 1'in altında, 24 ilçe 1'in üstündedir. En düşük Gazipaşa (0,73), en yüksek Burdur Merkez'dir (1,30). Poliçe dosyası değişince katsayılar değişmez.

## 43 ilçelik referans portföy

Katsayı poliçelere bağlı değildir. Teminat kararındaki [tür medyanı](tr61-teminat-karari.md) ise 43 ilçenin poliçelerinden hesaplanır. Bu yüzden kullanıcı tek ilçe seçtiğinde diğer 42 ilçenin poliçelerinin nereden geleceği bellidir. Her ilçe için sırayla ilk bulunan kaynak kullanılır:

Sıra | `portfoy` | Kaynak
---|---|---
1 | `secili` | Analiz edilen CSV (`--policeler`)
2 | `yuklenen` | Kullanıcı CSV'sinin ilçe filtresinden önceki hali (`--referans-policeler`)
3 | `varsayilan` | `data/policeler-tr61.csv`

Durum | `--referans-policeler` | Sonuç
---|---|---
Örnek portföy, tüm ilçeler | Gerekmez | 43 ilçe `secili`
Örnek portföy, ilçe filtresi | Gerekmez | Seçilen ilçenin kararları tam koşuyla aynı
Kullanıcı CSV'si, filtre yok | Gerekmez | CSV'de olmayan ilçeler `varsayilan`
Kullanıcı CSV'si, ilçe filtresi | **Zorunlu** | Seçilen ilçenin kararları, filtresiz kullanıcı CSV'siyle aynı

Seçili ilçenin poliçeleri `--referans-policeler` içindeki aynı ilçenin poliçeleriyle birebir aynı olmalıdır: kimlikler ve satırdaki bütün alanlar (`prim_tutari` hariç). Satır sırası fark etmez. Bir alan bile farklıysa Ajan 2 red verir. Filtre bu yüzden satırları süzmeli, değerleri yeniden biçimlendirmemelidir.

## Ajan 2 çıktısı

`prim_katsayisi` alanının adı değişmez, anlamı yukarıdaki formüldür. Şu alanlar V3'te **yoktur**: `ortalama_mevcut_prim_tl`, `ortalama_onerilen_prim_tl` (ilçe satırında ve `branslar` içinde) ve `prim_toplama_kurali`.

`payload.output.katsayi_referansi`:

Alan | İçerik
---|---
`yontem` | `ilce-riski / 43-ilce-ortalama-riski`
`ilce_sayisi` | 43
`ortalama_risk` | Yuvarlanmamış ortalama
`ilce_riskleri` | 43 satır: `il_anahtari`, `ilce_anahtari`, `risk_skoru`, `portfoy`. Tek ilçe seçildiğinde de 43 satırdır.
`yuklenen_data_ref` | `--referans-policeler` yolu veya `null`
`varsayilan_data_ref` | `data/policeler-tr61.csv`

Poliçe bazındaki `teminat_kararlari` ve `teminat_ozeti` alanları [teminat kararı kuralında](tr61-teminat-karari.md) tanımlıdır.

Poliçe CSV'sinde zorunlu sütunlar: `police_id`, `il`, `ilce`, `il_anahtari`, `police_turu`, `bina_yasi`, `teminat_tutari`, `deprem_teminati`. `prim_tutari` zorunlu değildir. Varsa okunmadan atılır, geçersiz bir değer de red nedeni olmaz.

```sh
python src/ajan2_analiz.py --input data/ajan1/tr61/tr61-deprem-arsivi-task-result.json --policeler data/policeler-tr61.csv --output analiz-v3.json --tr61-v3
```

## Ajan 3 denetimi

Ajan 3 bu hesabı Ajan 2'nin kodunu çağırmadan tekrarlar. Girdileri Ajan 1 zarfı, nüfus dosyası, analiz edilen CSV, varsa `--referans-policeler` ve varsayılan portföydür. Red vermesi gereken durumlar:

- `ilce_riskleri` 43 ilçeyi birer kez içermiyor ya da bir risk puanı veya `portfoy` değeri bağımsız hesaptan farklı.
- `ortalama_risk` bağımsız hesaptan `1e-8`'den fazla farklı.
- 43 katsayının yuvarlama öncesi ortalaması 1'den `1e-8`'den fazla farklı.
- Bir ilçenin katsayısı bağımsız hesaptan farklı.
- `--referans-policeler` verilmiş ve seçili bir ilçenin poliçe satırları oradakinden farklı.
- Çıktıda adı `_tl` ile biten bir alan veya `prim_tutari` var.

## Geçiş

V3 şu an yalnızca `--tr61-v3` ile çalışır. Varsayılan akış V2'dir ve Ajan 3 V3'ü henüz reddeder. Böylece parçalar ayrı PR'larla girerken `main` çalışır kalır.

1. Ajan 3 V3 denetimi eklenir.
2. Arayüz ve PDF V3 satırlarını TL sütunları olmadan gösterir.
3. `src/tr61_rapor.py` içindeki `REQUIRED_POLICY_COLUMNS` ve `validate_policies` çağrıları `prim_tutari` istemez (`require_premium=False`). `src/ajan3_denetim.py` başlık kontrolü de aynı şekilde güncellenir.
4. Çekirdek `--tr61-v3` bayrağını, filtreli kullanıcı CSV'sinde ayrıca `--referans-policeler` yolunu Ajan 2 ve Ajan 3'e geçirir. Varsayılan akış V3 olur, arayüzden V1 ve V2 seçenekleri kalkar.
5. `prim_tutari` sütunu portföy dosyalarından **en son** kaldırılır. V1 ve V2 hesabı ile eski `runs/` kayıtlarının yeniden denetimi bu sütunu kullanır. Bu yüzden dosyanın şimdiki hali önce `tests/fixtures/` altına kopyalanır ve eski kayıt testleri o kopyayı okur.

V1 ve V2 kodu eski kayıtların denetimi için kalır. V3'te `police_onerisi` metnini Ajan 2 yazar: [öneri sözleşmesi](tr61-oneri-sozlesmesi.md).
