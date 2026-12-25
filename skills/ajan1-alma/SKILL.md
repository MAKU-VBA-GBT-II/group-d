---
name: ajan1-alma
description: TR61 (Burdur, Isparta, Antalya) tarihsel deprem arşivi (KOERI zeqdb + Kandilli canlı + AFAD APIv2), GEM/EMME diri fay segmentleri ve EFEHR ESHM20 PGA/Ss/S1 tehlike eğrilerini fail-closed robots.txt kapısı ve red zarfı desteğiyle toplar.
---

# Ajan 1 — Web Verisi Alma (TR61 Perspektif Değişikliği — Issue #89)

Bu skill, EMİN SİGORTA (Grup D) için Çekirdek (Zed ACP) üzerinden **TR61 bölgesine (Burdur, Isparta, Antalya)** ait açık, oturum/parola/CAPTCHA gerektirmeyen tarihsel deprem ve jeolojik tehlike verilerini toplar:

1. **KOERI Tarihsel Deprem Veritabanı (`zeqdb`) + Kandilli Canlı Bülten (`lst0.asp`)** (`http://www.koeri.boun.edu.tr/sismo/zeqdb/submitRecSearchT.asp`, `http://www.koeri.boun.edu.tr/scripts/lst0.asp`) — 1900'den günümüze TR61 deprem arşivi, *Boğaziçi Üniversitesi KRDAE-BDTİM* akademik atfıyla (Issue #57 `@eofdred` onayı).
2. **AFAD Deprem Kataloğu (`event-catalog`, Playwright, UTC) + AFAD API v2** (`https://deprem.afad.gov.tr/event-catalog`, `https://servisnet.afad.gov.tr/apigateway/deprem/apiv2/event/filter`) — Antalya, Isparta ve Burdur için yıl yıl çekilen tarihsel AFAD kayıtları (UTC modunda, deniz kayıtları hariç) ile güncel canlı tamamlayıcı havuz (Issue #57 `@eofdred` onayı ve #121). Katalog erişilemezse program durmaz; Kandilli ile devam eder ve raporda bildirir.
3. **GEM Global Active Faults Database (EMME / MTA Emre vd.)** (`https://raw.githubusercontent.com/GEMScienceTools/gem-global-active-faults/master/geojson/gem_active_faults.geojson`) — TR61 + 50 km tampon bölgesindeki diri fay segmentleri, fay türleri ve kayma hızları (`mm/yıl`).
4. **EFEHR / ETH Zürich ESHM20 Sismik Tehlike REST API** (`https://efehr-services.ethz.ch/hazard/api/v1/curves`, `modelid=81`) — 43 resmi TR61 ilçesi için referans kaya ($V_{s30}=800\text{ m/s}$) PGA (475y / 2475y / 72y), $S_s$ (`SA[0.20s]`) ve $S_1$ (`SA[1.00s]`) olasılıksal yer ivmesi değerleri.

## Kaynak, erişim ve dayanıklılık kuralları

- **Fail-closed `robots.txt` kapısı:** Her kaynak için ağ çağrısı öncesi `evaluate_robots()` çalıştırılır. Açık `Disallow` (`DENIED`), ağ/timeout hatası veya bozuk yanıt durumunda hedef sayfa hiç açılmaz ve `robots-check` iziyle `status: "failed"` dönülür.
- **50.000 satır pencere bölme:** KOERI `zeqdb` sorgusu 45.000 satır eşiğine ulaştığında tarih penceresi otomatik ikiye bölünür; veri kaybı önlenir.
- **Hızlı artımlı canlı tazeleme vs. tam yenileme:** Zincir içi varsayılan `tr61-arsiv` çağrısı yerel 1914–günümüz tabanını yükleyip canlı Kandilli + AFAD APIv2 verileriyle birleştirir ve taze UTC `uretim_zamani` damgalar. `--full-refresh` tüm 1900–günümüz KOERI + GEM + EFEHR verilerini sıfırdan çeker.
- **Fay ve PGA verisinin tazeliği:** Yerel fay/PGA verisi 12 günü geçtiyse zincir içi `tr61-arsiv` çağrısı onu canlı kaynaklardan yeniler (yaklaşık 1 dakika). Yenileme eksik kalırsa yerel veri ve eski çekim tarihi korunur. 14 günü geçen kaynağı Ajan 3 reddeder.
- **Geri gönderme (red) döngüsü:** Ajan 2 veya Ajan 3'ten gelen red zarfı `--red-zarfi <yol>` ile okunur; `--tur` > `--max-tur` (varsayılan `2`) olduğunda ağ çağrısı yapılmadan kontrollü durulur.

## Çekirdek üzerinden çalıştırma komutları

```bash
# 1. Birincil akış — TR61 tarihsel deprem + canlı güncelleme + 43 ilçe fay/PGA tehlike özeti
python src/ajan1_toplayici.py --source tr61-arsiv --region TR61 --output data/ajan1/tr61/tr61-deprem-arsivi-task-result.json --run-id <UUID4> --seq 1

# 2. Tüm 1900-günümüz KOERI arşivi + GEM diri fay + EFEHR ESHM20 PGA tam yenileme
python src/ajan1_arsiv.py --region TR61 --full-refresh

# 3. Yalnızca 43 ilçe diri fay ve ESHM20 PGA tehlike katmanını güncelleme
python src/ajan1_tehlike.py

# 4. Geriye dönük uyumlu canlı AFAD / Kandilli kaynakları
python src/ajan1_toplayici.py --source afad --region TR61 --output data/ajan1/afad/afad-canli-task-result.json --run-id <UUID4> --seq 1
python src/ajan1_toplayici.py --source kandilli --region TR61 --output data/ajan1/kandilli/kandilli-canli-task-result.json --run-id <UUID4> --seq 1

# 5. Çevrimdışı self-test
python src/ajan1_toplayici.py --self-test
```

## Araç izi (`tool_trace`)

`payload.tool_trace` dizisi boş bırakılamaz. `red-zarfi-okuma`, `robots-check`, `tr61-archive-baseline`, `python-requests` (KOERI/AFAD/GEM/EFEHR) ve `tr61-hazard-merge` adımlarının her biri UTC zaman damgası ve `exit_code` ile kaydedilir.
