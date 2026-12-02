# İnşa Haftası 1 — Ajan 1 Kaynakları `robots.txt` ve Kullanım Şartları Doğrulama Raporu

> **Hazırlayan:** Ebru GÖNÜL (`ebruug-nl`) — Junior Ekip Üyesi (Ajan 1 Destek)  
> **Tarih:** 2026-12-02  
> **Kontrol Zamanı:** 2026-12-02T17:52Z (20:52 TRT)  
> **İlgili Çalışma:** PR #51 (`feat/ajan1-ortak-mesaj-sozlesmesi`) ve Ajan 1 açık kaynak doğrulaması  

---

## 1. Amaç
Bu rapor, Ajan 1 (Web Veri Toplama) kapsamında kullanılan açık deprem veri kaynaklarının (`AFAD` ve `GeoNet`) `robots.txt` dosyalarını ve kullanım şartlarını/politikalarını canlı HTTP/HTTPS istekleriyle gerçekten kontrol ederek doğrulamak amacıyla hazırlanmıştır.

---

## 2. Doğrulama Özeti

| Kaynak | Kontrol Edilen URL | HTTP Durumu | `Content-Type` | `robots.txt` / Kullanım Şartı Sonucu | Ajan 1 İçin Karar |
|---|---|---|---|---|---|
| **AFAD (Deprem alt alanı)** | `https://deprem.afad.gov.tr/robots.txt` | `200` | `text/html` | Geçerli `text/plain` `robots.txt` yerine HTML fallback sayfası (`AFAD \| deprem.gov.tr`) dönüyor. | **UNKNOWN (İhtiyatlı durdurma doğru)** |
| **AFAD (Deprem sayfası)** | `https://deprem.afad.gov.tr/last-earthquakes.html` | `200` | `text/html` | Son 100 deprem tablosu kamuya açık görüntülenebiliyor; ancak alt alanda açık bir scraping izni veya `robots.txt` direktifi yok. | Açık izin belgelenene kadar canlı tarama yapılmamalı |
| **AFAD (Ana site)** | `https://www.afad.gov.tr/robots.txt` | `200` | `text/plain` | `User-agent: *` için yalnızca `/kullanicilar`, `/ortak_icerik`, `/kurumlar`, `/Kurumlar`, `/Kullanicilar` yasaklı; arşiv/SEO botları engelli. | `deprem.afad.gov.tr` ayrı alt alan olduğundan onun yerine geçmez |
| **GeoNet (Web)** | `https://www.geonet.org.nz/robots.txt` | `200` | `text/plain` | `User-agent: *` için `/p/`, `/news/`, `/assets/`, `/images/`, `/app`, `/vabs/`, `/response/`, `/rss/`, `/feeds/`, `/mbl/` yasaklı. `/earthquake/weak`, `/disclaimer`, `/policy` **yasaklı değil**. | **`robots.txt`: ALLOWED** *(tek başına açık scraping izni anlamına gelmez; düşük hız ve atıf şartıyla)* |
| **GeoNet (API)** | `https://api.geonet.org.nz/robots.txt` | `200` | `text/plain` | `User-agent: *` için `/p/`, `/news/`, `/assets/`, `/network/` yasaklı; kamuya açık API uç noktaları izinli. | **`robots.txt`: ALLOWED** *(API dokümantasyonu ve politika uyumuyla)* |
| **GeoNet (QuakeSearch)** | `https://quakesearch.geonet.org.nz/robots.txt` | `200` | `text/plain` | `User-agent: *` için `Disallow: /` (tüm alan kapalı). | **DENIED (Kesinlikle taranmamalı)** |
| **GeoNet (Disclaimer & Policy)** | `https://www.geonet.org.nz/disclaimer` ve `/policy` | `200` | `text/html; charset=utf-8` | Veriler araştırma ve risk değerlendirmesi için ücretsiz sunuluyor; garanti verilmiyor, kaynak atfı/DOI kullanımı isteniyor. | Atıf ve sorumluluk reddi kaydıyla kullanılabilir |

---

## 3. Detaylı Bulgular

### 3.1. AFAD (`deprem.afad.gov.tr` ve `www.afad.gov.tr`)
- `https://deprem.afad.gov.tr/robots.txt` isteği HTTP `200` döndürmesine rağmen `Content-Type: text/html` başlığıyla yalnızca `AFAD | deprem.gov.tr` başlığını içeren bir HTML sayfası döndürmektedir.
- Bu nedenle Ajan 1 kodundaki (`src/ajan1_sources/afad.py` ve `base.py`) `evaluate_robots()` fonksiyonunun `text/plain` olmayan yanıtı `AccessStatus.UNKNOWN` olarak işaretleyip tarayıcıyı başlatmadan durdurması teknik ve etik açıdan doğrudur.
- `https://www.afad.gov.tr/robots.txt` geçerli `text/plain` formatındadır ancak `deprem.afad.gov.tr` alt alanını kapsamaz.

### 3.2. GeoNet (`www.geonet.org.nz`, `api.geonet.org.nz`, `quakesearch.geonet.org.nz`)
- **`www.geonet.org.nz/robots.txt`**: `https://www.geonet.org.nz/earthquake/weak` sayfası `Disallow` listesinde yer almamaktadır.
- **`quakesearch.geonet.org.nz/robots.txt`**: `Disallow: /` kuralı nedeniyle PR #51 içinde `BLOCKED_ORIGIN = "quakesearch.geonet.org.nz"` olarak engellenmiş olması tamamen doğrudur.
- **Kullanım Şartları (`disclaimer` ve `policy`):**
  - Veriler araştırma ve risk değerlendirmesi amacıyla ücretsiz ve kamuya açık sunulmaktadır.
  - GeoNet, program ve sponsorları (NHC, Earth Sciences NZ, LINZ, NEMA, MBIE) için atıf yapılmasını talep etmektedir:
    > *"We acknowledge the New Zealand GeoNet programme and its sponsors NHC, Earth Sciences NZ, LINZ, NEMA and MBIE for providing data/images used in this study."*
  - `https://api.geonet.org.nz/` üzerindeki API dokümantasyonu da Data Policy ve Disclaimer okunması koşuluyla kamuya açıktır.
  - Bununla birlikte `disclaimer` ve `policy` sayfalarında "otomatik HTML tarama (scraping) açıkça izinlidir" şeklinde ayrı bir ifade yer almadığından, PR #51'de belirtilen düşük istek hızı, sınırlı kayıt (en fazla 10 kayıt) ve atıf ilkesinin korunması uygundur.

---

## 4. Sonuç ve Öneri
- **AFAD:** `deprem.afad.gov.tr/robots.txt` geçerli `text/plain` direktifi sunmadığı için mevcut ihtiyatlı `UNKNOWN` politikası korunmalıdır.
- **GeoNet:** `www.geonet.org.nz/earthquake/weak` ve `api.geonet.org.nz` `robots.txt` açısından erişilebilir (`robots.txt: ALLOWED`, ancak tek başına açık scraping izni anlamına gelmez), `quakesearch.geonet.org.nz` ise `Disallow: /` ile kesinlikle kapalıdır. GeoNet verisi kullanılırken atıf metni çıktı/dokümantasyonda belirtilmelidir.

---

## 5. Ham HTTP Kanıtı
Canlı kontroller sırasında alınan HTTP durum kodları, `Content-Type` başlıkları ve `robots.txt` içerikleri [`logs/ajan1/ebru-kaynak-dogrulama-kanit.txt`](../../logs/ajan1/ebru-kaynak-dogrulama-kanit.txt) dosyasında kayıtlıdır.
