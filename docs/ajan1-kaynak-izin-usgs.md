# Ajan 1 kaynak izin değerlendirmesi — USGS ComCat

Değerlendirme tarihi: 2026-12-03 (UTC)

## Sonuç

Bu çalışmada AFAD kullanılmadı. GeoNet için kamuya açık veri ve CC BY 3.0 NZ lisansı, web sayfasında otomatik taramaya açık izin anlamına gelmediğinden GeoNet seçilmedi. Canlı verinin kaynağı USGS ComCat'in resmî `2.5_day.geojson` akışıdır. USGS resmî API dokümantasyonu, otomatik uygulamaların mümkün olduğunda gerçek zamanlı GeoJSON akışlarını kullanmasını açıkça önerir; erişim kılavuzu da Feed/API yöntemlerini uygulama entegrasyonu ve izleme için gösterir. Bu nedenle veri alma API akışıyla sınırlandırılmış, sayfa otomasyonu yalnızca akışın JavaScript ile gösterildiğini Playwright Chromium'da doğrulamak ve DOM kanıtını saklamak için kullanılmıştır.

`https://earthquake.usgs.gov/robots.txt` ayrı kontrol edildi ve HTTP 404 döndürdü; kaynak bir robots yönergesi sunmuyor. Bu yanıt izin yönergesi olarak yorumlanmadı. Otomatik erişim kararı robots dosyasına değil, USGS'nin otomatik uygulamalar için resmî akışı açıkça tarif etmesine dayandırıldı. Veri akışına tek bir düşük hacimli istek yapıldı; AFAD erişim engeline gidilmedi.

## Ayrı politika kontrolleri

| Kontrol | Resmî kanıt | Değerlendirme |
|---|---|---|
| Kullanım koşulları / erişim yöntemi | [Earthquake Catalog API](https://earthquake.usgs.gov/fdsnws/event/1/) ve [ComCat erişim yöntemleri](https://earthquake.usgs.gov/data/catalog/access/) | Otomatik uygulamalara gerçek zamanlı GeoJSON akışlarını kullanma yönlendirmesi var. Genel web sayfasını kazımak için ayrı izin ileri sürülmüyor; alınan veri resmî akıştan geldi. |
| Veri politikası | [ANSS Data and Products Policy](https://www.usgs.gov/media/files/anss-data-and-products-policy) | USGS Earthquake Hazards Program ANSS veri/ürün politikası; sayfa kullanım kaynağını Public Domain olarak listeliyor. |
| Lisans / atıf | [USGS Copyrights and Credits](https://www.usgs.gov/information-policies-and-instructions/copyrights-and-credits) | USGS'nin ürettiği veri ve bilgilerin ABD'de kamu malı olduğu belirtiliyor; uygun atıf isteniyor. Kayıtlar `U.S. Geological Survey, Earthquake Hazards Program` olarak kaynaklandırıldı. Ortak katkılı olaylardaki üçüncü taraf materyalleri için sayfadaki istisna notu geçerlidir. |
| robots.txt | `https://earthquake.usgs.gov/robots.txt` | Chromium yanıtı HTTP 404 (`Not Found`). Erişilebilir robots yönergesi bulunamadı; 404 izin/disallow kuralı olarak sunulmuyor. |

GeoNet karşılaştırması: [GeoNet Disclaimer](https://www.geonet.org.nz/disclaimer) ve [GeoNet Data Policy](https://www.geonet.org.nz/policy) kamuya açıklık/atıf koşullarını verir ancak web scraping veya otomatik taramaya açık bir izin beyanı bulunamadı. CC BY 3.0 NZ lisansı tek başına tarama izni kabul edilmedi. AFAD erişim engeli aşılmadı.

## Canlı çalışma kanıtı

- Playwright Chromium sayfa yanıtı: HTTP 200 (`https://earthquake.usgs.gov/earthquakes/map/`); JS ile oluşturulan liste DOM'dan okundu.
- Resmî akış yanıtı: HTTP 200 (`https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/2.5_day.geojson`); akışta 60 özellik vardı.
- DOM ve akışta eşleşen ilk 10 olay alındı. Her kayıt bu çalışmanın gerçek akış yanıtından üretildi; önceki çalışma dosyalarından kayıt aktarılmadı ve sentetik değer eklenmedi.
- Ortak v1.3 alanları `src/ajan1_validation.py` ile doğrulandı. Kaynağın vermediği il/ilçe gibi değerler `null` ve `eksik_alanlar` olarak bırakıldı.
- HTML, ilk 10 DOM satırı, ham ilk 10 GeoJSON özelliği, doğrulanmış kayıtlar ve task_result dosyaları `data/ajan1/usgs/` altındadır. İşlem günlüğü `logs/ajan1/usgs/` altındadır.

Bu dosya bir kaynak uygunluğu kaydıdır; canlı sismik katalog verilerinin ön değerlendirme niteliğinde olabileceği ve güncellenebileceği dikkate alınmalıdır.
