# TR61 Deprem Arşivi — AFAD Geçmiş Kayıtları, Tekilleştirme ve Risk Etkisi Doğrulaması (#121)

Bu belge, Issue #121 kapsamında **AFAD Deprem Kataloğu** (`https://deprem.afad.gov.tr/event-catalog`, 1990–2026) tarihsel kayıtlarının Playwright ile **UTC** modunda TR61 arşivine eklenmesi, **20+ tarihsel deprem üzerinden tekilleştirme kuralı denetimi** ve **43 TR61 ilçesi önce/sonra risk–katsayı değişimi** kanıtlarını içerir.

## 1. Kaynak Dağılımı Özeti (UTC)

| Kaynak | Ham tekil kayıt | Tarih aralığı (UTC) | Arşivdeki rolü / açıklama |
|---|---:|---|---|
| Kandilli (B.Ü. KRDAE-BDTİM `zeqdb` + canlı `lst0.asp`) | 8852 | 1914-10-03 – 2026-12-25 | 4275 yalnız Kandilli + 4577 AFAD ile ortak |
| AFAD (Deprem Kataloğu 1990–2026 + APIv2) | 8245 | 1990-07-05 – 2026-12-25 | 3668 yalnız AFAD + 4577 Kandilli ile ortak (6403 deniz/körfez kaydı hariç) |
| İki kaynakta ortak (bir kez sayılan) | 4577 | 1990 – 2026 | Kural: `±15 sn (2005 öncesi ±30 sn) ve ±0.5°` (1-1 UTC eşleme) |
| **Birleşik tekil toplam** | **12520** | **1914-10-03 – 2026-12-25** | **ANTALYA: 5886 · BURDUR: 3877 · ISPARTA: 2757** |

- **Neden 1990'dan başlıyor?** AFAD Deprem Kataloğu 1900–1989 aralığı için Antalya, Burdur ve Isparta illerinde `totalCount = 0` döndürmektedir; dijital AFAD katalog kayıtları 1990'dan başlamaktadır.
- **Deniz kayıtları:** AFAD kataloğundan yıl yıl çekilen toplam **14.632** ham kaydın **6.403**'ü açık deniz/körfez (`Akdeniz`, `Körfezi` vb.) olup karasal ilçe hesabını bozmamak için bilinçli elenmiştir. `Burdur Gölü`, `Salda Gölü` gibi iç göl kayıtları karasal ilçeye eşlenerek korunmuştur.
- **Saat dilimi (UTC) güvenliği:** Katalog sayfası varsayılan olarak TSİ (UTC+3) açıldığından Playwright oturumu açılışta **UTC** düğmesine geçirilir (tablo başlığı UTC doğrulanamazsa açık `TRT -> UTC` dönüşümü yapılır). Çapraz kontrol sonucunda ±3 saat kaymalı tekrar bulunmadığı doğrulandı.
- **Hata durumunda kesintisiz çalışma:** Katalog erişilemezse veya `robots.txt` engeli oluşursa program durmaz; Kandilli verisiyle devam eder ve bunu hem Ajan 3 Markdown raporunda hem kurumsal PDF raporunun kaynak bölümünde açık uyarıyla bildirir.

## 2. 20 Deprem Elle Karşılaştırma ve Tekilleştirme Kuralı İncelemesi

Mevcut kural olan `±15 sn` ve `±0,25°` eşiği 1990–2026 dönemindeki gerçek Kandilli–AFAD çiftleri üzerinde test edilmiştir. 2005 sonrası modern ağ kayıtlarının çoğunda zaman farkı `0–4 sn`, konum farkı `0,02°–0,15°` aralığında kalırken; **iki önemli bulgu** tespit edilmiştir:

1. **Eski yıllarda (1990–2004) kaba yuvarlama ve zaman belirsizliği:** 1990 ve 1992'de AFAD bazı koordinatları tam dereceye (`37.0, 30.0`, `37.0, 31.0`) yuvarladığı için `Δenlem/Δboylam` `0,31°–0,44°` bandına çıkmakta; `1991-04-14` Burdur/Altınyayla depreminde (M=3.7/3.8, `0,01°` fark) zaman farkı `30 sn` olmaktadır.
2. **Ağlar arası konum farkı (`0,25°–0,50°`):** 1990–2026 genelinde `≤15 sn` içinde (hatta çoğu `0–3 sn` farkla) meydana gelen **193** gerçek ortak deprem `0,25°–0,50°` aralığında olduğu için eski `0,25°` eşiğiyle çift sayılıyordu.

Bu nedenle tekilleştirme eşiği **`±15 sn` (2005 öncesi `±30 sn`) ve `±0,50°`** olarak güncellenmiştir (2010 sonrası 40–55 sn aralıklı artçı deprem dizilerini yanlış birleştirmemek için `>15 sn` genişletmesi yalnızca 2005 öncesiyle sınırlandırılmıştır).

| # | Kandilli (UTC · İlçe · M · Konum) | AFAD (UTC · İlçe · M · Konum) | Δt (sn) | ΔEnlem (°) | ΔBoylam (°) | Eski kural (15s/0.25°) | Yeni kural |
|---:|---|---|---:|---:|---:|---|---|
| 1 | `1990-08-07 13:09:20Z` Burdur/Altınyayla M=4.0 `(37.03, 29.56)` | `1990-08-07 13:09:21Z` Antalya/Korkuteli M=4.0 `(37.00, 30.00)` | 1.0 | 0.030 | 0.440 | Kaçıyordu | **Eşleşti** |
| 2 | `1990-09-03 00:04:45Z` Burdur/Gölhisar M=4.5 `(37.04, 29.53)` | `1990-09-03 00:04:45Z` Burdur/Altınyayla M=4.3 `(37.01, 29.50)` | 0.0 | 0.030 | 0.030 | Eşleşti | **Eşleşti** |
| 3 | `1991-04-14 10:35:52Z` Burdur/Altınyayla M=3.7 `(36.90, 29.40)` | `1991-04-14 10:35:22Z` Burdur/Altınyayla M=3.8 `(36.91, 29.41)` | 30.0 | 0.010 | 0.010 | Kaçıyordu | **Eşleşti** |
| 4 | `1991-07-27 15:04:37Z` Burdur/Tefenni M=4.0 `(37.29, 29.72)` | `1991-07-27 15:04:44Z` Burdur/Tefenni M=4.2 `(37.29, 29.73)` | 7.0 | 0.000 | 0.010 | Eşleşti | **Eşleşti** |
| 5 | `1992-03-26 16:16:19Z` Antalya/Serik M=4.6 `(37.31, 30.95)` | `1992-03-26 16:16:21Z` Antalya/Serik M=5.0 `(37.00, 31.00)` | 2.0 | 0.310 | 0.050 | Kaçıyordu | **Eşleşti** |
| 6 | `1998-04-17 16:24:57Z` Isparta/Merkez M=3.4 `(37.87, 30.63)` | `1998-04-17 16:24:57Z` Isparta/Merkez M=3.0 `(37.71, 30.50)` | 0.0 | 0.160 | 0.130 | Eşleşti | **Eşleşti** |
| 7 | `1998-11-09 03:53:04Z` Antalya/Aksu M=3.7 `(37.10, 30.81)` | `1998-11-09 03:53:11Z` Burdur/Merkez M=3.6 `(37.59, 30.42)` | 7.0 | 0.490 | 0.390 | Kaçıyordu | **Eşleşti** |
| 8 | `1999-02-26 13:56:49Z` Isparta/Gelendost M=3.6 `(38.17, 30.89)` | `1999-02-26 13:56:51Z` Isparta/Gelendost M=3.5 `(38.15, 30.91)` | 2.0 | 0.020 | 0.020 | Eşleşti | **Eşleşti** |
| 9 | `1999-08-26 06:35:57Z` Isparta/Senirkent M=3.8 `(38.12, 30.58)` | `1999-08-26 06:36:13Z` Isparta/Eğirdir M=3.8 `(38.01, 30.80)` | 16.0 | 0.110 | 0.220 | Kaçıyordu | **Eşleşti** |
| 10 | `1999-10-03 15:48:52Z` Antalya/Kemer M=3.9 `(36.42, 30.59)` | `1999-10-03 15:48:54Z` Antalya/Kumluca M=3.9 `(36.46, 30.37)` | 2.0 | 0.040 | 0.220 | Eşleşti | **Eşleşti** |
| 11 | `2000-03-22 22:18:01Z` Isparta/Gelendost M=3.3 `(38.15, 30.97)` | `2000-03-22 22:18:01Z` Isparta/Gelendost M=3.3 `(38.10, 31.13)` | 0.0 | 0.050 | 0.160 | Eşleşti | **Eşleşti** |
| 12 | `2002-05-01 20:51:14Z` Antalya/Kemer M=4.0 `(36.49, 30.48)` | `2002-05-01 20:51:11Z` Antalya/Finike M=3.7 `(36.36, 30.21)` | 3.0 | 0.128 | 0.270 | Kaçıyordu | **Eşleşti** |
| 13 | `2005-07-07 19:31:43Z` Antalya/Döşemealtı M=3.3 `(37.17, 30.45)` | `2005-07-07 19:31:47Z` Burdur/Bucak M=3.0 `(37.35, 30.30)` | 4.0 | 0.174 | 0.150 | Eşleşti | **Eşleşti** |
| 14 | `2007-06-27 08:42:21Z` Isparta/Sütçüler M=3.4 `(37.42, 31.23)` | `2007-06-27 08:42:21Z` Isparta/Sütçüler M=3.2 `(37.52, 31.21)` | 0.0 | 0.098 | 0.018 | Eşleşti | **Eşleşti** |
| 15 | `2010-01-02 04:06:37Z` Antalya/Korkuteli M=2.8 `(37.10, 29.83)` | `2010-01-02 04:06:40Z` Burdur/Çavdır M=2.9 `(37.01, 29.76)` | 3.0 | 0.092 | 0.061 | Eşleşti | **Eşleşti** |
| 16 | `2014-08-24 23:46:58Z` Burdur/Ağlasun M=2.7 `(37.66, 30.64)` | `2014-08-24 23:46:57Z` Burdur/Ağlasun M=2.8 `(37.59, 30.69)` | 1.0 | 0.073 | 0.043 | Eşleşti | **Eşleşti** |
| 17 | `2016-05-04 18:23:31Z` Burdur/Bucak M=2.4 `(37.40, 30.59)` | `2016-05-04 18:23:31Z` Burdur/Merkez M=1.8 `(37.78, 30.54)` | 0.0 | 0.378 | 0.051 | Kaçıyordu | **Eşleşti** |
| 18 | `2020-01-01 01:57:25Z` Antalya/Korkuteli M=1.5 `(37.25, 30.43)` | `2020-01-01 01:57:25Z` Antalya/Döşemealtı M=1.4 `(37.23, 30.48)` | 0.0 | 0.023 | 0.054 | Eşleşti | **Eşleşti** |
| 19 | `2024-08-15 17:24:24Z` Antalya/Döşemealtı M=2.9 `(37.12, 30.54)` | `2024-08-15 17:24:24Z` Antalya/Döşemealtı M=2.7 `(37.16, 30.60)` | 0.0 | 0.044 | 0.056 | Eşleşti | **Eşleşti** |
| 20 | `2026-12-17 01:46:10Z` Burdur/Merkez M=1.7 `(37.66, 29.98)` | `2026-12-17 01:46:10Z` Burdur/Merkez M=1.8 `(37.62, 30.03)` | 0.0 | 0.039 | 0.043 | Eşleşti | **Eşleşti** |

## 3. Önce vs Sonra — 43 TR61 İlçesi Risk Puanı ve V3 Katsayı Değişimi

- **43 ilçe ortalama riski:** `48.77` → **`49.57`** (`+0.80` puan)
- **Katsayı dağılımı:** 1,00'in altı `19` → **`19`** · tam 1,00 `0` → **`1`** · 1,00'in üstü `24` → **`23`**
- **Teminat kararları (#110):** artır `43` → **`42`** · koru `90` → **`90`** · azalt `14` → **`15`**
- **#112 örnek sayılarındaki farkın nedeni:** AFAD Deprem Kataloğu'ndan gelen 3.668 yeni karasal TR61 depremi özellikle önceden az kayıtlı ilçelerde (İbradı, Kepez, Gönen, Kaş, Aksu) sıklık/enerji/maksimum büyüklük metriklerini güncelleyerek 43 ilçe ortalama riskini `48,77`'den `49,57`'ye taşımıştır. Payda büyüdüğü için en yüksek riskli Burdur Merkez (`1,30` → `1,29`) ve Gölhisar (`1,22` → `1,21`) katsayıları `0,01` gerilerken, düşük riskli Gazipaşa (`0,73`), Alanya (`0,86`) ve Isparta Merkez (`1,02`) sabit kalmıştır.

| İl / İlçe | Risk (Önce) | Risk (Sonra) | Δ Risk | Katsayı (Önce) | Katsayı (Sonra) | Δ Katsayı |
|---|---:|---:|---:|---:|---:|---:|
| BURDUR / Merkez | 63.3 | 63.8 | +0.5 | 1.30 | 1.29 | -0.01 |
| BURDUR / Gölhisar | 59.5 | 60.1 | +0.6 | 1.22 | 1.21 | -0.01 |
| ISPARTA / Gelendost | 56.2 | 56.7 | +0.5 | 1.15 | 1.14 | -0.01 |
| ANTALYA / Korkuteli | 55.8 | 56.3 | +0.5 | 1.14 | 1.14 | +0.00 |
| BURDUR / Yeşilova | 55.7 | 56.3 | +0.6 | 1.14 | 1.14 | +0.00 |
| ANTALYA / Kaş | 54.5 | 56.2 | +1.7 | 1.12 | 1.13 | +0.01 |
| ISPARTA / Eğirdir | 55.1 | 55.8 | +0.7 | 1.13 | 1.13 | +0.00 |
| ISPARTA / Yalvaç | 54.0 | 54.7 | +0.7 | 1.11 | 1.10 | -0.01 |
| BURDUR / Çavdır | 53.6 | 54.5 | +0.9 | 1.10 | 1.10 | +0.00 |
| BURDUR / Altınyayla | 53.0 | 54.3 | +1.3 | 1.09 | 1.10 | +0.01 |
| ANTALYA / Döşemealtı | 53.5 | 54.1 | +0.6 | 1.10 | 1.09 | -0.01 |
| ISPARTA / Keçiborlu | 53.6 | 54.1 | +0.5 | 1.10 | 1.09 | -0.01 |
| BURDUR / Karamanlı | 52.3 | 52.5 | +0.2 | 1.07 | 1.06 | -0.01 |
| ISPARTA / Aksu | 51.6 | 52.4 | +0.8 | 1.06 | 1.06 | +0.00 |
| ANTALYA / Elmalı | 51.6 | 52.3 | +0.7 | 1.06 | 1.06 | +0.00 |
| ANTALYA / Konyaaltı | 51.9 | 52.0 | +0.1 | 1.06 | 1.05 | -0.01 |
| ANTALYA / Manavgat | 50.5 | 51.6 | +1.1 | 1.04 | 1.04 | +0.00 |
| ANTALYA / Kemer | 50.5 | 50.7 | +0.2 | 1.04 | 1.02 | -0.02 |
| BURDUR / Tefenni | 49.9 | 50.7 | +0.8 | 1.02 | 1.02 | +0.00 |
| ISPARTA / Merkez | 49.9 | 50.5 | +0.6 | 1.02 | 1.02 | +0.00 |
| BURDUR / Bucak | 49.7 | 50.1 | +0.4 | 1.02 | 1.01 | -0.01 |
| ISPARTA / Senirkent | 49.6 | 50.1 | +0.5 | 1.02 | 1.01 | -0.01 |
| ANTALYA / Kumluca | 49.2 | 49.9 | +0.7 | 1.01 | 1.01 | +0.00 |
| ANTALYA / Serik | 49.1 | 49.4 | +0.3 | 1.01 | 1.00 | -0.01 |
| ANTALYA / Demre | 48.3 | 49.0 | +0.7 | 0.99 | 0.99 | +0.00 |
| ISPARTA / Şarkikaraağaç | 47.7 | 48.6 | +0.9 | 0.98 | 0.98 | +0.00 |
| ANTALYA / Kepez | 46.4 | 48.5 | +2.1 | 0.95 | 0.98 | +0.03 |
| ISPARTA / Atabey | 46.1 | 46.5 | +0.4 | 0.95 | 0.94 | -0.01 |
| ANTALYA / Muratpaşa | 45.4 | 46.1 | +0.7 | 0.93 | 0.93 | +0.00 |
| ANTALYA / Finike | 45.1 | 45.8 | +0.7 | 0.92 | 0.92 | +0.00 |
| ISPARTA / Gönen | 43.8 | 45.8 | +2.0 | 0.90 | 0.92 | +0.02 |
| BURDUR / Kemer | 45.4 | 45.7 | +0.3 | 0.93 | 0.92 | -0.01 |
| ANTALYA / Akseki | 44.6 | 45.5 | +0.9 | 0.91 | 0.92 | +0.01 |
| ISPARTA / Sütçüler | 45.1 | 45.5 | +0.4 | 0.92 | 0.92 | +0.00 |
| BURDUR / Ağlasun | 45.0 | 45.3 | +0.3 | 0.92 | 0.91 | -0.01 |
| ANTALYA / Aksu | 43.3 | 44.8 | +1.5 | 0.89 | 0.90 | +0.01 |
| ANTALYA / İbradı | 40.8 | 44.4 | +3.6 | 0.84 | 0.90 | +0.06 |
| ISPARTA / Uluborlu | 43.4 | 44.4 | +1.0 | 0.89 | 0.90 | +0.01 |
| ANTALYA / Alanya | 42.0 | 42.5 | +0.5 | 0.86 | 0.86 | +0.00 |
| ISPARTA / Yenişarbademli | 40.0 | 41.0 | +1.0 | 0.82 | 0.83 | +0.01 |
| ANTALYA / Gündoğmuş | 38.4 | 39.1 | +0.7 | 0.79 | 0.79 | +0.00 |
| BURDUR / Çeltikçi | 36.9 | 37.6 | +0.7 | 0.76 | 0.76 | +0.00 |
| ANTALYA / Gazipaşa | 35.8 | 36.2 | +0.4 | 0.73 | 0.73 | +0.00 |
