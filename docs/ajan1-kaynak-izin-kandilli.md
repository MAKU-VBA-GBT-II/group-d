# Ajan 1 Kaynak İzin ve Kullanım Koşulu Doğrulaması — Kandilli Rasathanesi (B.Ü. KRDAE-BDTİM)

**Tarih:** 2026-12-05 (UTC)  
**Hazırlayan:** Mehmet Emin EMEK (`emin-emek` — Ajan 1)

## 1. Kontrol Edilen Adresler

| Kontrol | Adres (URL) | HTTP Durumu | `Content-Type` | Sonuç |
|---|---|---|---|---|
| `robots.txt` | `http://www.koeri.boun.edu.tr/robots.txt` | `404` | `text/html` | Tanımlı `robots.txt` dosyası bulunmuyor (`Disallow` kısıtı yok; açık `Allow` yönergesi de yok). |
| Son Depremler Bülteni | `http://www.koeri.boun.edu.tr/scripts/lst0.asp` | `200` | `text/html` (`windows-1254`) | Kamuya açık gerçek zamanlı deprem listesi; giriş, parola veya captcha gerektirmiyor; kişisel veri içermiyor. |
| KRDAE Ana / Telif Sayfası | `http://www.koeri.boun.edu.tr/sismo/2/tr/` | `200` | `text/html; charset=UTF-8` | Resmî telif ve kullanım koşulları metni yer alıyor. |

## 2. Resmî Kullanım Koşulu ve Telif Metni

Sayfa üzerinde yayımlanan resmî uyarı metni:

> *"Değerli ziyaretçiler; Sitemizde yayımlanan her türlü bilgi, veri ve haritalara ilişkin telif hakları münhasıran Boğaziçi Üniversitesi Rektörlüğü’ne ait olup, Boğaziçi Üniversitesi Kandilli Rasathanesi ve Deprem Araştırma Enstitüsü Bölgesel Deprem-Tsunami İzleme Ve Değerlendirme Merkezi kaynak gösterilerek kullanılabilir. Söz konusu bilgi, veri ve haritalar Boğaziçi Üniversitesi Rektörlüğü’nün yazılı izni ve onayı olmadan herhangi bir şekilde ticari amaçlı kullanılamaz."*

## 3. Ajan 1 Kullanım Kararı ve Kurallar

- **Akademik (ticari olmayan) ders projesi kapsamı:** Kaynak gösterimi (*Boğaziçi Üniversitesi KRDAE-BDTİM*) yapılarak kullanılması resmî metne uygundur.
- **Teknik kısıt ve özen:** Ayrı bir API dokümantasyonu ve `text/plain` `robots.txt` bulunmadığından `src/ajan1_toplayici.py` içinde istek öncesi bekleme (`--wait-sec`), tekil düşük hacimli HTTP GET isteği ve açık `User-Agent` uygulanır.
- **Tarayıcı gereksinimi:** Kandilli bülteni HTTP GET ile çekilebildiğinden Duyuru 11'deki *"tarayıcı gerektiren en az 1 gerçek kaynak"* şartı tek başına Kandilli ile değil, **AFAD Son Depremler Portalı (Playwright Chromium)** ile karşılanmaktadır.
