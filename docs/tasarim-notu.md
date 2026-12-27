# Emin Sigorta rapor tasarım notu (#113)

PDF raporunun logosu, renkleri ve yazı tipleri. Değerler `assets/marka/marka.css` içinde değişken olarak durur. Şablon ve grafikler renk kodunu elle yazmak yerine bu dosyayı esas alır.

## Logo

İşaret bir "E" harfidir. Üç yatay çizgi yer katmanlarını, sağdaki kayma fay hattını, sabit duran gövde sigortanın güvencesini anlatır. Bu proje için çizildi, gerçek bir şirketin logosuna dayanmaz.

Dosya | Kullanım
---|---
`assets/marka/logo-yatay.svg` | Antette. İşaret ve şirket adı birlikte, harfler çizime çevrilmiştir.
`assets/marka/logo-isaret.svg` | Yalnızca işaret, açık zeminde
`assets/marka/logo-isaret-beyaz.svg` | Koyu zeminde
`assets/marka/logo-isaret-tek-renk.svg` | Siyah beyaz baskıda

- Antette `logo-yatay.svg` yaklaşık 10 mm yüksekliğinde.
- En küçük boy 5 mm. Çevresinde işaretin dörtte biri kadar boşluk kalır.
- Oranı bozulmaz, döndürülmez, gölge eklenmez.

## Renkler

Değişken | Kod | Kullanım
---|---|---
`--marka-koyu` | `#0E3A53` | Başlıklar, antet çizgisi, tablo başlığı
`--marka-ana` | `#0B6699` | Katsayısı 1'in altındaki ilçeler, `azalt`
`--marka-vurgu` | `#BF4F26` | Katsayısı 1'in üstündeki ilçeler, `artır`
`--gri-orta` | `#7A878E` | Katsayısı 1,00 olan ilçeler, `koru`
`--gri-metin`, `--gri-ikincil` | `#1F2A30`, `#5B6870` | Metin, açıklama
`--gri-cizgi`, `--gri-zemin` | `#D5DBDE`, `#F3F5F6` | Çizgi, zemin

Mavi ve kiremit birlikte renk körlüğü denetiminden geçti (en zayıf fark ΔE 17,4, hedef 8). Yine de renk tek başına anlam taşımaz: yanında her zaman "ortalamanın %12 üstünde" ya da `artır` gibi bir yazı bulunur. Tablo yazıları gri metin renginde kalır, renk yanındaki noktada kullanılır.

## Yazı tipleri

Yazı tipi | Kullanım | Lisans
---|---|---
Source Serif 4 Semibold | Başlıklar, öne çıkan sayılar, şirket adı | SIL OFL 1.1
Source Sans 3 Regular ve Semibold | Metin, tablo, grafik yazıları | SIL OFL 1.1

Dosyalar ve lisansları `assets/marka/fonts/` altındadır. Kaynakları Adobe'nin [source-sans](https://github.com/adobe-fonts/source-sans) ve [source-serif](https://github.com/adobe-fonts/source-serif) depolarıdır. Rapor bu dosyaları kullanır, bilgisayarda kurulu yazı tipine veya internete bağlı kalmaz. Grafikler de aynı dosyaları matplotlib'e yükler:

```python
from matplotlib import font_manager
for dosya in Path("assets/marka/fonts").glob("*.ttf"):
    font_manager.fontManager.addfont(dosya)
plt.rcParams["font.family"] = "Source Sans 3"
```

matplotlib'de yarı kalın kesimin adı `Source Sans 3 Semibold`, başlık yazı tipininki `Source Serif 4 Semibold`.

Yer | Boy
---|---:
Rapor başlığı | 25 pt
Bölüm başlığı | 15 pt
Öne çıkan sayı | 22 pt
Metin | 10 pt (en az 9,5)
Antet ve alt bilgi | 9,5 pt
Tablo | 9 pt (en az 8,5)
Grafik ve harita yazısı | 8–9 pt (en az 8)

## Sayfa

- Dikey A4. Kenar boşlukları: yanlar 18 mm, üst 14 mm, alt 13 mm.
- **Üstte:** solda `logo-yatay.svg`, sağda rapor türü, altında ince koyu çizgi.
- **Altta:** "MAKÜ VBA II · Grup D · Eğitim amaçlıdır", rapor numarası, sayfa numarası. Gerçek adres veya telefon yazılmaz.
- Sayılar sağa hizalı, ondalık ayırıcı virgül (`.sayi` sınıfı).
- Kutu, gölge ve arka plan rengi yerine çizgi ve boşluk kullanılır.

## Son kontrol listesi

- [ ] Her sayfada antet, rapor numarası ve sayfa numarası var.
- [ ] ğ, ş, ı, İ, ç, ö, ü doğru görünüyor.
- [ ] Kesilen, taşan veya üst üste binen yazı yok, en uzun öneri cümlesi dahil.
- [ ] Tablo satırı sayfa sonunda bölünmüyor, başlık her sayfada tekrar ediyor.
- [ ] Metin en az 9,5, tablo en az 8,5 punto.
- [ ] Tek ilçe seçildiğinde sayfa düzeni bozulmuyor.
- [ ] Siyah beyaz baskıda üstünde ve altında ayrımı yazıdan anlaşılıyor.
- [ ] TL cinsinden poliçe fiyatı yok.
